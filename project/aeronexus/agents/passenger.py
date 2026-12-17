"""Agent 2: Passenger Impact, Missed Connections & Rebooking Eligibility Agent."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from aeronexus.agents.llm_client import GroqResilientClient
from aeronexus.agents.state import DisruptionState
from aeronexus.extensions import db
from aeronexus.models import Booking, Flight

_TIER_PRIORITY = {"platinum": 0, "gold": 1, "silver": 2, "standard": 3}


def analyze_passengers(
    flight: Flight,
    flight_delay_findings: dict[str, Any],
    min_connection_minutes: int = 45,
    llm_client: GroqResilientClient | None = None,
) -> dict[str, Any]:
    """Deterministically compute affected passengers, missed connections, and rebooking options."""
    disruption_type = flight_delay_findings["disruption_type"]
    projected_arr = datetime.fromisoformat(flight_delay_findings["projected_arr"])

    bookings = (
        Booking.query.filter(
            Booking.flight_id == flight.id,
            Booking.booking_status != "cancelled",
        )
        .all()
    )

    # Track remaining seats across candidate rebooking flights so we never overbook
    all_flights = Flight.query.filter(
        Flight.id != flight.id,
        Flight.status.notin_(["cancelled", "diverted", "departed", "arrived"]),
    ).order_by(Flight.estimated_dep.asc()).all()
    remaining_seats = {f.id: f.seats_available for f in all_flights}

    # Sort bookings by tier + special assistance so priority pax get seats first
    sorted_bookings = sorted(
        bookings,
        key=lambda b: (
            0 if (b.passenger and b.passenger.special_assistance) else 1,
            _TIER_PRIORITY.get(b.passenger.loyalty_tier if b.passenger else "standard", 3),
            b.id,
        ),
    )

    affected_passengers: list[dict[str, Any]] = []
    missed_connections: list[dict[str, Any]] = []
    rebooking_options: list[dict[str, Any]] = []

    for booking in sorted_bookings:
        pax = booking.passenger
        pax_name = pax.full_name if pax else "Unknown"
        tier = pax.loyalty_tier if pax else "standard"
        special = bool(pax.special_assistance) if pax else False

        needs_rebooking = disruption_type in ("cancellation", "diversion")
        missed_conn = False
        conn_flight = booking.connecting_flight

        if conn_flight is not None:
            if disruption_type in ("cancellation", "diversion"):
                missed_conn = True
            else:
                conn_gap_min = int(
                    (conn_flight.estimated_dep - projected_arr).total_seconds() // 60
                )
                if conn_gap_min < min_connection_minutes:
                    missed_conn = True
                    needs_rebooking = True

        if missed_conn and conn_flight is not None:
            missed_connections.append(
                {
                    "booking_id": booking.id,
                    "pnr": booking.pnr,
                    "passenger_id": booking.passenger_id,
                    "passenger_name": pax_name,
                    "missed_flight_id": conn_flight.id,
                    "missed_flight_number": conn_flight.flight_number,
                    "connection_airport": conn_flight.origin_code,
                    "min_connection_minutes": min_connection_minutes,
                }
            )

        recommended_flight = None
        if needs_rebooking:
            # Determine origin/destination needed for the passenger's unfulfilled leg
            if disruption_type in ("cancellation", "diversion"):
                needed_origin = flight.origin_code
                needed_dest = conn_flight.destination_code if conn_flight else flight.destination_code
                earliest_dep = flight.scheduled_dep
            else:
                needed_origin = conn_flight.origin_code
                needed_dest = conn_flight.destination_code
                earliest_dep = projected_arr + timedelta(minutes=min_connection_minutes)

            for cand in all_flights:
                if (
                    cand.origin_code == needed_origin
                    and cand.destination_code == needed_dest
                    and cand.estimated_dep >= earliest_dep
                    and remaining_seats.get(cand.id, 0) > 0
                ):
                    recommended_flight = cand
                    remaining_seats[cand.id] -= 1
                    break

            # Secondary search: if direct to final destination isn't found and had connection, match primary leg
            if recommended_flight is None and disruption_type in ("cancellation", "diversion"):
                for cand in all_flights:
                    if (
                        cand.origin_code == flight.origin_code
                        and cand.destination_code == flight.destination_code
                        and cand.estimated_dep >= flight.scheduled_dep
                        and remaining_seats.get(cand.id, 0) > 0
                    ):
                        recommended_flight = cand
                        remaining_seats[cand.id] -= 1
                        break

            rebooking_options.append(
                {
                    "booking_id": booking.id,
                    "pnr": booking.pnr,
                    "passenger_id": booking.passenger_id,
                    "passenger_name": pax_name,
                    "loyalty_tier": tier,
                    "special_assistance": special,
                    "original_flight_id": booking.flight_id,
                    "missed_connecting_flight_id": conn_flight.id if missed_conn and conn_flight else None,
                    "recommended_flight_id": recommended_flight.id if recommended_flight else None,
                    "recommended_flight_number": (
                        recommended_flight.flight_number if recommended_flight else None
                    ),
                    "recommended_dep": (
                        recommended_flight.estimated_dep.isoformat() if recommended_flight else None
                    ),
                    "eligible": recommended_flight is not None,
                    "reason": (
                        f"Eligible alternate {recommended_flight.flight_number} with open seat"
                        if recommended_flight
                        else "No eligible alternate flight with open seats; manual desk rebooking required"
                    ),
                }
            )

        affected_passengers.append(
            {
                "booking_id": booking.id,
                "pnr": booking.pnr,
                "passenger_id": booking.passenger_id,
                "passenger_name": pax_name,
                "loyalty_tier": tier,
                "special_assistance": special,
                "missed_connection": missed_conn,
                "needs_rebooking": needs_rebooking,
                "recommended_flight_number": (
                    recommended_flight.flight_number if recommended_flight else None
                ),
            }
        )

    deterministic_summary = (
        f"{len(affected_passengers)} passenger booking(s) affected on {flight.flight_number}; "
        f"{len(missed_connections)} missed connection(s) detected (MCT={min_connection_minutes}m); "
        f"{sum(1 for r in rebooking_options if r['eligible'])}/{len(rebooking_options)} rebooking(s) matched automatically."
    )

    summary = deterministic_summary
    if llm_client is not None:
        summary, _ = llm_client.summarize_text(
            system_prompt="You are an airline Passenger Care agent. Summarize passenger impact in 2 sentences.",
            user_prompt=(
                f"Flight {flight.flight_number}: affected={len(affected_passengers)}, "
                f"missed_connections={len(missed_connections)}, rebookings={rebooking_options}"
            ),
            deterministic_fallback=deterministic_summary,
        )

    return {
        "affected_count": len(affected_passengers),
        "missed_connection_count": len(missed_connections),
        "rebooking_needed_count": len(rebooking_options),
        "affected_passengers": affected_passengers,
        "missed_connections": missed_connections,
        "rebooking_options": rebooking_options,
        "summary": summary,
    }


def make_passenger_node(llm_client: GroqResilientClient):
    def passenger_node(state: DisruptionState) -> dict[str, Any]:
        flight = db.session.get(Flight, state["flight_id"])
        if flight is None:
            raise ValueError(f"Flight id={state['flight_id']} not found")

        mct = int(state.get("config_limits", {}).get("min_connection_minutes", 45))
        findings = analyze_passengers(
            flight=flight,
            flight_delay_findings=state["flight_delay_findings"],
            min_connection_minutes=mct,
            llm_client=llm_client,
        )
        trace = list(state.get("agent_trace", []))
        trace.append("passenger")
        return {"passenger_findings": findings, "agent_trace": trace}

    return passenger_node
