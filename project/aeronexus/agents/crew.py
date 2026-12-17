"""Agent 5: Crew Duty-Time (FDTL) Compliance & Replacement Agent."""

from __future__ import annotations

from typing import Any

from aeronexus.agents.llm_client import GroqResilientClient
from aeronexus.agents.state import DisruptionState
from aeronexus.extensions import db
from aeronexus.models import CrewMember, Flight


def _leg_duration_hours(flight: Flight) -> float:
    return max(0.5, (flight.scheduled_arr - flight.scheduled_dep).total_seconds() / 3600.0)


def analyze_crew(
    flight: Flight,
    flight_delay_findings: dict[str, Any],
    fdtl_limits: dict[str, float],
    llm_client: GroqResilientClient | None = None,
) -> dict[str, Any]:
    """Deterministically check configurable FDTL limits and assign standby replacements."""
    max_duty = float(fdtl_limits.get("max_duty_hours", 10.0))
    max_flight = float(fdtl_limits.get("max_flight_hours", 8.0))
    min_rest = float(fdtl_limits.get("min_rest_hours", 12.0))
    warning_threshold = float(fdtl_limits.get("warning_threshold_hours", 1.5))

    disruption_type = flight_delay_findings["disruption_type"]
    delay_hours = max(0, int(flight_delay_findings.get("delay_minutes", 0))) / 60.0

    # Check primary flight + downstream rotation flights
    flights_to_check: list[tuple[Flight, float]] = [(flight, delay_hours)]
    for ds in flight_delay_findings.get("downstream_flights", []):
        ds_flight = db.session.get(Flight, ds["flight_id"])
        if ds_flight is not None:
            ds_delay_h = max(0, int(ds.get("propagated_delay_minutes", 0))) / 60.0
            flights_to_check.append((ds_flight, ds_delay_h))

    used_replacement_ids: set[int] = set()
    evaluations: list[dict[str, Any]] = []
    violations: list[dict[str, Any]] = []
    replacements: list[dict[str, Any]] = []

    for target_flight, extra_delay_h in flights_to_check:
        leg_hours = _leg_duration_hours(target_flight)
        assigned_crew = CrewMember.query.filter_by(assigned_flight_id=target_flight.id).all()

        for member in assigned_crew:
            projected_duty = round(member.duty_hours_logged + extra_delay_h + leg_hours, 2)
            projected_flight = round(member.flight_hours_logged + leg_hours, 2)
            insufficient_rest = member.rest_hours_since_last < min_rest
            exceeds_duty = projected_duty > max_duty
            exceeds_flight = projected_flight > max_flight
            is_violation = exceeds_duty or exceeds_flight or insufficient_rest
            near_limit = (
                not is_violation
                and (
                    (max_duty - projected_duty) <= warning_threshold
                    or (max_flight - projected_flight) <= warning_threshold
                )
            )

            entry = {
                "crew_id": member.id,
                "employee_id": member.employee_id,
                "full_name": member.full_name,
                "role": member.role,
                "flight_id": target_flight.id,
                "flight_number": target_flight.flight_number,
                "base_airport_code": member.base_airport_code,
                "projected_duty_hours": projected_duty,
                "projected_flight_hours": projected_flight,
                "rest_hours_since_last": member.rest_hours_since_last,
                "fdtl_violation": is_violation,
                "fdtl_warning": near_limit,
                "violation_reasons": [
                    r
                    for r, flag in (
                        (f"Projected duty {projected_duty}h > {max_duty}h limit", exceeds_duty),
                        (f"Projected flight {projected_flight}h > {max_flight}h limit", exceeds_flight),
                        (f"Rest {member.rest_hours_since_last}h < {min_rest}h minimum", insufficient_rest),
                    )
                    if flag
                ],
            }
            evaluations.append(entry)

            if is_violation:
                violations.append(entry)
                # Only need active replacement if the flight is actually operating (not cancelled)
                if disruption_type != "cancellation":
                    candidates = (
                        CrewMember.query.filter(
                            CrewMember.base_airport_code == target_flight.origin_code,
                            CrewMember.role == member.role,
                            CrewMember.status.in_(["standby", "rested"]),
                            CrewMember.assigned_flight_id.is_(None),
                        )
                        .order_by(CrewMember.duty_hours_logged.asc())
                        .all()
                    )
                    chosen: CrewMember | None = None
                    for cand in candidates:
                        if cand.id in used_replacement_ids:
                            continue
                        if (
                            cand.rest_hours_since_last >= min_rest
                            and (cand.duty_hours_logged + leg_hours) <= max_duty
                            and (cand.flight_hours_logged + leg_hours) <= max_flight
                        ):
                            chosen = cand
                            used_replacement_ids.add(cand.id)
                            break

                    replacements.append(
                        {
                            "flight_id": target_flight.id,
                            "flight_number": target_flight.flight_number,
                            "role": member.role,
                            "outgoing_crew_id": member.id,
                            "outgoing_crew_name": member.full_name,
                            "replacement_crew_id": chosen.id if chosen else None,
                            "replacement_crew_name": chosen.full_name if chosen else None,
                            "resolved": chosen is not None,
                        }
                    )

    deterministic_summary = (
        f"Audited {len(evaluations)} crew assignment(s) against FDTL limits "
        f"(duty<={max_duty}h, flight<={max_flight}h, rest>={min_rest}h): "
        f"{len(violations)} violation(s), {sum(1 for r in replacements if r['resolved'])} standby replacement(s) matched."
    )
    summary = deterministic_summary
    if llm_client is not None:
        summary, _ = llm_client.summarize_text(
            system_prompt="You are an Airline Crew Scheduling FDTL agent. Summarize crew compliance & swaps in 2 sentences.",
            user_prompt=f"Violations={violations}, Replacements={replacements}",
            deterministic_fallback=deterministic_summary,
        )

    return {
        "limits_applied": {
            "max_duty_hours": max_duty,
            "max_flight_hours": max_flight,
            "min_rest_hours": min_rest,
            "warning_threshold_hours": warning_threshold,
        },
        "evaluated_count": len(evaluations),
        "violation_count": len(violations),
        "evaluations": evaluations,
        "violations": violations,
        "replacements": replacements,
        "summary": summary,
    }


def make_crew_node(llm_client: GroqResilientClient):
    def crew_node(state: DisruptionState) -> dict[str, Any]:
        flight = db.session.get(Flight, state["flight_id"])
        if flight is None:
            raise ValueError(f"Flight id={state['flight_id']} not found")

        limits = state.get("config_limits", {})
        findings = analyze_crew(
            flight=flight,
            flight_delay_findings=state["flight_delay_findings"],
            fdtl_limits=limits,
            llm_client=llm_client,
        )
        trace = list(state.get("agent_trace", []))
        trace.append("crew")
        return {"crew_findings": findings, "agent_trace": trace}

    return crew_node
