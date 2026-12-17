"""Agent 3: Gate Conflict Detection & Deterministic Reassignment Agent."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from aeronexus.agents.llm_client import GroqResilientClient
from aeronexus.agents.state import DisruptionState
from aeronexus.extensions import db
from aeronexus.models import Flight, Gate

_COMPATIBLE_GATE_SIZES = {
    "narrowbody": {"narrowbody", "widebody"},
    "widebody": {"widebody"},
}


def _windows_overlap(start_a: datetime, end_a: datetime, start_b: datetime, end_b: datetime) -> bool:
    return start_a < end_b and start_b < end_a


def _flight_gate_window(flight: Flight, dep_override: datetime | None = None) -> tuple[datetime, datetime]:
    dep = dep_override or flight.estimated_dep
    return dep - timedelta(minutes=45), dep + timedelta(minutes=15)


def analyze_gates(
    flight: Flight,
    flight_delay_findings: dict[str, Any],
    llm_client: GroqResilientClient | None = None,
) -> dict[str, Any]:
    """Deterministically detect gate conflicts and propose conflict-free reassignments."""
    disruption_type = flight_delay_findings["disruption_type"]
    diversion_airport = flight_delay_findings.get("diversion_airport_code")
    projected_dep = datetime.fromisoformat(flight_delay_findings["projected_dep"])
    projected_arr = datetime.fromisoformat(flight_delay_findings["projected_arr"])

    conflicts: list[dict[str, Any]] = []
    reassignments: list[dict[str, Any]] = []

    # Build list of (flight_obj, airport_code, window_start, window_end, reason) to evaluate
    checks: list[tuple[Flight, str, datetime, datetime, str]] = []

    if disruption_type == "diversion" and diversion_airport:
        checks.append(
            (
                flight,
                diversion_airport,
                projected_arr,
                projected_arr + timedelta(minutes=60),
                f"Diversion arrival gate required at {diversion_airport}",
            )
        )
    elif disruption_type != "cancellation":
        w_start, w_end = _flight_gate_window(flight, projected_dep)
        checks.append((flight, flight.origin_code, w_start, w_end, "Shifted departure window"))

    # Also check downstream rotation flights
    for ds in flight_delay_findings.get("downstream_flights", []):
        if ds["projected_status"] == "aircraft_unavailable":
            continue
        ds_flight = db.session.get(Flight, ds["flight_id"])
        if ds_flight is not None:
            ds_dep = datetime.fromisoformat(ds["projected_dep"])
            w_start, w_end = _flight_gate_window(ds_flight, ds_dep)
            checks.append(
                (ds_flight, ds_flight.origin_code, w_start, w_end, "Downstream rotation delay")
            )

    for target_flight, airport_code, win_start, win_end, reason in checks:
        allowed_sizes = _COMPATIBLE_GATE_SIZES.get(target_flight.aircraft_size, {"narrowbody", "widebody"})
        airport_gates = (
            Gate.query.filter_by(airport_code=airport_code)
            .filter(Gate.status != "maintenance")
            .order_by(Gate.id.asc())
            .all()
        )
        other_flights = (
            Flight.query.filter(
                Flight.id != target_flight.id,
                Flight.origin_code == airport_code,
                Flight.status != "cancelled",
                Flight.gate_id.isnot(None),
            ).all()
        )

        # Does current gate conflict (wrong airport, size mismatch, or time overlap)?
        current_gate = target_flight.gate if target_flight.gate and target_flight.gate.airport_code == airport_code else None
        has_conflict = current_gate is None
        conflict_reasons: list[str] = []

        if current_gate is None:
            conflict_reasons.append(f"No gate assigned at {airport_code}")
        else:
            if current_gate.size_category not in allowed_sizes:
                has_conflict = True
                conflict_reasons.append(
                    f"Gate {current_gate.gate_code} ({current_gate.size_category}) incompatible with {target_flight.aircraft_size}"
                )
            for other in other_flights:
                if other.gate_id == current_gate.id:
                    o_start, o_end = _flight_gate_window(other)
                    if _windows_overlap(win_start, win_end, o_start, o_end):
                        has_conflict = True
                        conflict_reasons.append(
                            f"Overlaps with {other.flight_number} at gate {current_gate.gate_code}"
                        )

        if has_conflict:
            conflict_entry = {
                "flight_id": target_flight.id,
                "flight_number": target_flight.flight_number,
                "airport_code": airport_code,
                "current_gate_id": current_gate.id if current_gate else None,
                "current_gate_code": current_gate.gate_code if current_gate else None,
                "reason": "; ".join(conflict_reasons) or reason,
            }
            conflicts.append(conflict_entry)

            # Find conflict-free compatible gate
            chosen_gate: Gate | None = None
            for gate in airport_gates:
                if gate.size_category not in allowed_sizes:
                    continue
                if current_gate and gate.id == current_gate.id:
                    continue
                busy = False
                for other in other_flights:
                    if other.gate_id == gate.id:
                        o_start, o_end = _flight_gate_window(other)
                        if _windows_overlap(win_start, win_end, o_start, o_end):
                            busy = True
                            break
                if not busy:
                    chosen_gate = gate
                    break

            reassignments.append(
                {
                    "flight_id": target_flight.id,
                    "flight_number": target_flight.flight_number,
                    "airport_code": airport_code,
                    "from_gate_code": current_gate.gate_code if current_gate else None,
                    "to_gate_id": chosen_gate.id if chosen_gate else None,
                    "to_gate_code": chosen_gate.gate_code if chosen_gate else None,
                    "resolved": chosen_gate is not None,
                }
            )

    deterministic_summary = (
        f"{len(conflicts)} gate conflict(s) detected; "
        f"{sum(1 for r in reassignments if r['resolved'])}/{len(reassignments)} reassigned to compatible conflict-free gates."
    )
    summary = deterministic_summary
    if llm_client is not None:
        summary, _ = llm_client.summarize_text(
            system_prompt="You are an Airport Gate Operations agent. Summarize gate conflicts & reassignments in 2 sentences.",
            user_prompt=f"Conflicts={conflicts}, Reassignments={reassignments}",
            deterministic_fallback=deterministic_summary,
        )

    return {
        "conflict_count": len(conflicts),
        "conflicts": conflicts,
        "reassignments": reassignments,
        "summary": summary,
    }


def make_gate_node(llm_client: GroqResilientClient):
    def gate_node(state: DisruptionState) -> dict[str, Any]:
        flight = db.session.get(Flight, state["flight_id"])
        if flight is None:
            raise ValueError(f"Flight id={state['flight_id']} not found")

        findings = analyze_gates(
            flight=flight,
            flight_delay_findings=state["flight_delay_findings"],
            llm_client=llm_client,
        )
        trace = list(state.get("agent_trace", []))
        trace.append("gate")
        return {"gate_findings": findings, "agent_trace": trace}

    return gate_node
