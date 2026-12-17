"""Human-in-the-loop approval gate and recovery plan execution service."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Callable

from aeronexus.extensions import db
from aeronexus.models import Baggage, Booking, CrewMember, Flight, Gate, RecoveryPlan, utc_now
from aeronexus.services.audit import record_audit


def approve_and_execute_plan(
    plan_id: int,
    operator_username: str,
    notification_dispatcher: Callable[[RecoveryPlan, str], list[dict]] | None = None,
    user_id: int | None = None,
) -> dict:
    """Approve a pending recovery plan and deterministically execute all approved actions."""
    plan = db.session.get(RecoveryPlan, plan_id)
    if plan is None:
        raise ValueError(f"RecoveryPlan id={plan_id} not found")
    if plan.status != "pending_approval":
        raise ValueError(f"RecoveryPlan id={plan_id} is already '{plan.status}'")

    disruption = plan.disruption
    findings = json.loads(plan.agent_findings_json)
    now = utc_now()

    plan.status = "approved"
    plan.approved_by = operator_username
    plan.approved_at = now

    executed_summary = {
        "crew_swaps": 0,
        "gate_reassignments": 0,
        "passenger_rebookings": 0,
        "baggage_updates": 0,
        "downstream_updates": 0,
        "notifications_dispatched": 0,
    }

    # 1. Execute Crew Swaps
    for rep in findings.get("crew", {}).get("replacements", []):
        if rep.get("resolved") and rep.get("replacement_crew_id"):
            outgoing = db.session.get(CrewMember, rep["outgoing_crew_id"])
            incoming = db.session.get(CrewMember, rep["replacement_crew_id"])
            if outgoing:
                outgoing.assigned_flight_id = None
                outgoing.status = "off_duty"
            if incoming:
                incoming.assigned_flight_id = rep["flight_id"]
                incoming.status = "on_duty"
                if incoming.duty_start_at is None:
                    incoming.duty_start_at = now
            executed_summary["crew_swaps"] += 1

    # 2. Execute Gate Reassignments
    for g_rep in findings.get("gate", {}).get("reassignments", []):
        if g_rep.get("resolved") and g_rep.get("to_gate_id"):
            flt = db.session.get(Flight, g_rep["flight_id"])
            new_gate = db.session.get(Gate, g_rep["to_gate_id"])
            if flt and new_gate:
                if flt.gate_id:
                    old_gate = db.session.get(Gate, flt.gate_id)
                    if old_gate:
                        old_gate.status = "available"
                flt.gate_id = new_gate.id
                new_gate.status = "occupied"
                executed_summary["gate_reassignments"] += 1

    # 3. Execute Passenger Rebookings
    for reb in findings.get("passenger", {}).get("rebooking_options", []):
        if reb.get("eligible") and reb.get("recommended_flight_id"):
            booking = db.session.get(Booking, reb["booking_id"])
            target_flight = db.session.get(Flight, reb["recommended_flight_id"])
            if booking and target_flight and target_flight.seats_available > 0:
                booking.rebooked_flight_id = target_flight.id
                booking.booking_status = "rebooked"
                target_flight.seats_booked += 1
                executed_summary["passenger_rebookings"] += 1

    # 4. Execute Baggage Reroutes / Holds
    for bag_act in findings.get("baggage", {}).get("bag_actions", []):
        bag = db.session.get(Baggage, bag_act["baggage_id"])
        if bag:
            if bag_act["action"] == "reroute" and bag_act.get("target_flight_id"):
                bag.status = "rerouted"
                bag.target_flight_id = bag_act["target_flight_id"]
                executed_summary["baggage_updates"] += 1
            elif bag_act["action"] == "hold":
                bag.status = "hold"
                if bag_act.get("hold_airport"):
                    bag.location_airport_code = bag_act["hold_airport"]
                executed_summary["baggage_updates"] += 1

    # 5. Execute Downstream Flight Updates
    for ds in findings.get("flight_delay", {}).get("downstream_flights", []):
        ds_flt = db.session.get(Flight, ds["flight_id"])
        if ds_flt:
            ds_flt.status = ds["projected_status"]
            ds_flt.delay_minutes = ds["propagated_delay_minutes"]
            if ds["propagated_delay_minutes"] > 0:
                ds_flt.estimated_dep = ds_flt.scheduled_dep + timedelta(
                    minutes=ds["propagated_delay_minutes"]
                )
                ds_flt.estimated_arr = ds_flt.scheduled_arr + timedelta(
                    minutes=ds["propagated_delay_minutes"]
                )
            executed_summary["downstream_updates"] += 1

    # 6. Dispatch notifications (only after operator approval!)
    if notification_dispatcher is not None:
        try:
            dispatched = notification_dispatcher(plan, operator_username, user_id=user_id)
        except TypeError:
            dispatched = notification_dispatcher(plan, operator_username)
        executed_summary["notifications_dispatched"] = len(dispatched)

    plan.status = "executed"
    plan.executed_at = utc_now()
    if disruption:
        disruption.status = "resolved"

    record_audit(
        actor=operator_username,
        action="recovery_plan_approved_and_executed",
        entity_type="recovery_plan",
        entity_id=plan.id,
        details=executed_summary,
        user_id=user_id,
    )
    db.session.commit()
    return {"plan": plan.to_dict(), "executed": executed_summary}


def reject_plan(
    plan_id: int, operator_username: str, reason: str, user_id: int | None = None
) -> dict:
    """Reject a pending recovery plan without executing any mutations or messages."""
    plan = db.session.get(RecoveryPlan, plan_id)
    if plan is None:
        raise ValueError(f"RecoveryPlan id={plan_id} not found")
    if plan.status != "pending_approval":
        raise ValueError(f"RecoveryPlan id={plan_id} is already '{plan.status}'")

    plan.status = "rejected"
    plan.approved_by = operator_username
    plan.approved_at = utc_now()
    plan.rejection_reason = reason.strip()
    if plan.disruption:
        plan.disruption.status = "rejected"

    record_audit(
        actor=operator_username,
        action="recovery_plan_rejected",
        entity_type="recovery_plan",
        entity_id=plan.id,
        details={"reason": plan.rejection_reason},
        user_id=user_id,
    )
    db.session.commit()
    return plan.to_dict()
