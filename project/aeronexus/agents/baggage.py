"""Agent 4: Baggage Rerouting & Holding Agent."""

from __future__ import annotations

from typing import Any

from aeronexus.agents.llm_client import GroqResilientClient
from aeronexus.agents.state import DisruptionState
from aeronexus.extensions import db
from aeronexus.models import Baggage, Flight


def analyze_baggage(
    flight: Flight,
    flight_delay_findings: dict[str, Any],
    passenger_findings: dict[str, Any],
    llm_client: GroqResilientClient | None = None,
) -> dict[str, Any]:
    """Deterministically identify bags needing rerouting, holding, or transfer monitoring."""
    disruption_type = flight_delay_findings["disruption_type"]
    diversion_airport = flight_delay_findings.get("diversion_airport_code")

    rebook_by_booking = {
        opt["booking_id"]: opt for opt in passenger_findings.get("rebooking_options", [])
    }
    missed_booking_ids = {
        m["booking_id"] for m in passenger_findings.get("missed_connections", [])
    }

    bags = Baggage.query.filter(Baggage.current_flight_id == flight.id).all()

    actions: list[dict[str, Any]] = []
    reroute_count = 0
    hold_count = 0

    for bag in bags:
        rebook_info = rebook_by_booking.get(bag.booking_id)
        if rebook_info and rebook_info.get("eligible"):
            action_type = "reroute"
            target_flight_id = rebook_info["recommended_flight_id"]
            target_flight_number = rebook_info["recommended_flight_number"]
            hold_airport = None
            reason = f"Passenger rebooked onto {target_flight_number}; reroute bag."
            reroute_count += 1
        elif disruption_type in ("cancellation", "diversion") or bag.booking_id in missed_booking_ids:
            action_type = "hold"
            target_flight_id = None
            target_flight_number = None
            hold_airport = diversion_airport if disruption_type == "diversion" and diversion_airport else bag.location_airport_code
            reason = f"Hold bag at {hold_airport} pending passenger rebooking confirmation."
            hold_count += 1
        else:
            action_type = "monitor_transfer"
            target_flight_id = bag.target_flight_id
            target_flight_number = None
            hold_airport = None
            reason = "Flight delayed within connection margin; prioritize ramp transfer."

        actions.append(
            {
                "baggage_id": bag.id,
                "tag_number": bag.tag_number,
                "booking_id": bag.booking_id,
                "passenger_id": bag.passenger_id,
                "action": action_type,
                "target_flight_id": target_flight_id,
                "target_flight_number": target_flight_number,
                "hold_airport": hold_airport,
                "weight_kg": bag.weight_kg,
                "reason": reason,
            }
        )

    deterministic_summary = (
        f"Evaluated {len(actions)} bag(s) on {flight.flight_number}: "
        f"{reroute_count} marked for rerouting, {hold_count} placed on hold."
    )
    summary = deterministic_summary
    if llm_client is not None:
        summary, _ = llm_client.summarize_text(
            system_prompt="You are an Airline Baggage Operations agent. Summarize baggage actions in 2 sentences.",
            user_prompt=f"Flight {flight.flight_number}: bags={actions}",
            deterministic_fallback=deterministic_summary,
        )

    return {
        "total_bags_checked": len(actions),
        "reroute_count": reroute_count,
        "hold_count": hold_count,
        "bag_actions": actions,
        "summary": summary,
    }


def make_baggage_node(llm_client: GroqResilientClient):
    def baggage_node(state: DisruptionState) -> dict[str, Any]:
        flight = db.session.get(Flight, state["flight_id"])
        if flight is None:
            raise ValueError(f"Flight id={state['flight_id']} not found")

        findings = analyze_baggage(
            flight=flight,
            flight_delay_findings=state["flight_delay_findings"],
            passenger_findings=state["passenger_findings"],
            llm_client=llm_client,
        )
        trace = list(state.get("agent_trace", []))
        trace.append("baggage")
        return {"baggage_findings": findings, "agent_trace": trace}

    return baggage_node
