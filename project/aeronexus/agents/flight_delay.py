"""Agent 1: Flight Delay & Downstream Rotation Agent."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from aeronexus.agents.llm_client import GroqResilientClient
from aeronexus.agents.state import DisruptionState
from aeronexus.extensions import db
from aeronexus.models import Flight

DEFAULT_TURNAROUND_MINUTES = 35


def analyze_flight_delay(
    flight: Flight,
    disruption_type: str,
    cause: str,
    delay_minutes: int,
    diversion_airport_code: str | None = None,
    llm_client: GroqResilientClient | None = None,
) -> dict[str, Any]:
    """Deterministically compute severity and downstream aircraft rotation impacts."""
    effective_delay = max(0, delay_minutes)
    if disruption_type in ("cancellation", "diversion"):
        new_est_dep = flight.scheduled_dep
        new_est_arr = flight.scheduled_arr
    else:
        new_est_dep = flight.scheduled_dep + timedelta(minutes=effective_delay)
        new_est_arr = flight.scheduled_arr + timedelta(minutes=effective_delay)

    # Walk downstream rotations linked via previous_flight_id
    downstream: list[dict[str, Any]] = []
    visited_ids = {flight.id}
    frontier = [
        (
            flight,
            new_est_arr,
            disruption_type in ("cancellation", "diversion"),
        )
    ]

    while frontier:
        parent_flight, parent_arr, parent_unavailable = frontier.pop(0)
        children = Flight.query.filter_by(previous_flight_id=parent_flight.id).all()
        for child in children:
            if child.id in visited_ids:
                continue
            visited_ids.add(child.id)
            if parent_unavailable:
                child_delay = 0
                child_status = "aircraft_unavailable"
                child_est_dep = child.scheduled_dep
                child_est_arr = child.scheduled_arr
            else:
                earliest_ready = parent_arr + timedelta(minutes=DEFAULT_TURNAROUND_MINUTES)
                propagated_delay = max(
                    0, int((earliest_ready - child.scheduled_dep).total_seconds() // 60)
                )
                child_delay = propagated_delay
                child_status = "delayed" if propagated_delay > 0 else child.status
                child_est_dep = child.scheduled_dep + timedelta(minutes=propagated_delay)
                child_est_arr = child.scheduled_arr + timedelta(minutes=propagated_delay)

            downstream.append(
                {
                    "flight_id": child.id,
                    "flight_number": child.flight_number,
                    "origin_code": child.origin_code,
                    "destination_code": child.destination_code,
                    "propagated_delay_minutes": child_delay,
                    "projected_status": child_status,
                    "projected_dep": child_est_dep.isoformat(),
                    "projected_arr": child_est_arr.isoformat(),
                }
            )
            frontier.append((child, child_est_arr, parent_unavailable))

    # Deterministic severity classification
    if disruption_type in ("cancellation", "diversion") or effective_delay >= 120:
        severity = "critical"
    elif effective_delay >= 60 or len(downstream) >= 2:
        severity = "high"
    elif effective_delay >= 25 or any(d["propagated_delay_minutes"] >= 15 for d in downstream):
        severity = "medium"
    else:
        severity = "low"

    deterministic_summary = (
        f"Flight {flight.flight_number} ({flight.origin_code}->{flight.destination_code}) "
        f"experienced a {disruption_type} ({effective_delay}m) due to '{cause}'. "
        f"Severity assessed as {severity.upper()}; {len(downstream)} downstream rotation flight(s) affected."
    )

    summary = deterministic_summary
    summary_source = "rule_based"
    if llm_client is not None:
        summary, summary_source = llm_client.summarize_text(
            system_prompt="You are an airline OCC Flight Delay specialist. Summarize concisely in 2 sentences.",
            user_prompt=(
                f"Flight {flight.flight_number} {flight.origin_code}->{flight.destination_code}, "
                f"type={disruption_type}, delay={effective_delay}m, cause={cause}, "
                f"diversion={diversion_airport_code}, severity={severity}, downstream={downstream}"
            ),
            deterministic_fallback=deterministic_summary,
        )

    return {
        "flight_id": flight.id,
        "flight_number": flight.flight_number,
        "origin_code": flight.origin_code,
        "destination_code": flight.destination_code,
        "disruption_type": disruption_type,
        "cause": cause,
        "delay_minutes": effective_delay,
        "diversion_airport_code": diversion_airport_code,
        "severity": severity,
        "projected_dep": new_est_dep.isoformat(),
        "projected_arr": new_est_arr.isoformat(),
        "downstream_flights": downstream,
        "summary": summary,
        "summary_source": summary_source,
    }


def make_flight_delay_node(llm_client: GroqResilientClient):
    def flight_delay_node(state: DisruptionState) -> dict[str, Any]:
        flight = db.session.get(Flight, state["flight_id"])
        if flight is None:
            raise ValueError(f"Flight id={state['flight_id']} not found")

        findings = analyze_flight_delay(
            flight=flight,
            disruption_type=state["disruption_type"],
            cause=state["cause"],
            delay_minutes=state.get("delay_minutes", 0),
            diversion_airport_code=state.get("diversion_airport_code"),
            llm_client=llm_client,
        )
        trace = list(state.get("agent_trace", []))
        trace.append("flight_delay")
        return {"flight_delay_findings": findings, "agent_trace": trace}

    return flight_delay_node
