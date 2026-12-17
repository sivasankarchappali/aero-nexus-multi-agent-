"""Agent 6: Resolution & Prioritised Recovery Plan Agent."""

from __future__ import annotations

import json
from typing import Any

from aeronexus.agents.llm_client import GroqResilientClient
from aeronexus.agents.state import DisruptionState, RecoveryPlanSchema


def build_rule_based_plan(state: DisruptionState) -> dict[str, Any]:
    """Deterministic fallback plan builder conforming strictly to RecoveryPlanSchema."""
    delay_f = state["flight_delay_findings"]
    pax_f = state["passenger_findings"]
    gate_f = state["gate_findings"]
    bag_f = state["baggage_findings"]
    crew_f = state["crew_findings"]

    actions: list[dict[str, Any]] = []
    priority = 1

    # 1. Crew FDTL violations first (safety & legality gate)
    for rep in crew_f.get("replacements", []):
        actions.append(
            {
                "priority": priority,
                "category": "crew",
                "title": f"Swap {rep['role']} on {rep['flight_number']}",
                "description": (
                    f"Replace {rep['outgoing_crew_name']} (FDTL limit exceeded) with "
                    f"{rep['replacement_crew_name'] or 'manual standby escalation'}."
                ),
                "target_id": rep["flight_id"],
                "recommended_action": {
                    "type": "crew_swap",
                    "flight_id": rep["flight_id"],
                    "outgoing_crew_id": rep["outgoing_crew_id"],
                    "replacement_crew_id": rep["replacement_crew_id"],
                },
                "estimated_impact": "Maintains FDTL legal compliance and avoids crew timeout cancellation",
            }
        )
        priority += 1

    # 2. Gate conflicts
    for gate_rep in gate_f.get("reassignments", []):
        actions.append(
            {
                "priority": priority,
                "category": "gate",
                "title": f"Reassign gate for {gate_rep['flight_number']} at {gate_rep['airport_code']}",
                "description": (
                    f"Move from {gate_rep['from_gate_code'] or 'unassigned'} to gate "
                    f"{gate_rep['to_gate_code'] or 'remote stand (manual)'}."
                ),
                "target_id": gate_rep["flight_id"],
                "recommended_action": {
                    "type": "gate_reassignment",
                    "flight_id": gate_rep["flight_id"],
                    "to_gate_id": gate_rep["to_gate_id"],
                    "to_gate_code": gate_rep["to_gate_code"],
                },
                "estimated_impact": "Eliminates ramp congestion and turnaround gate overlap",
            }
        )
        priority += 1

    # 3. Passenger rebookings
    for rebook in pax_f.get("rebooking_options", []):
        if rebook["eligible"]:
            actions.append(
                {
                    "priority": priority,
                    "category": "passenger",
                    "title": f"Rebook {rebook['pnr']} ({rebook['passenger_name']}) to {rebook['recommended_flight_number']}",
                    "description": rebook["reason"],
                    "target_id": rebook["booking_id"],
                    "recommended_action": {
                        "type": "rebook_passenger",
                        "booking_id": rebook["booking_id"],
                        "recommended_flight_id": rebook["recommended_flight_id"],
                    },
                    "estimated_impact": "Protects onward itinerary and issues updated QR boarding link",
                }
            )
            priority += 1

    # 4. Baggage reroutes / holds
    for bag in bag_f.get("bag_actions", []):
        if bag["action"] in ("reroute", "hold"):
            actions.append(
                {
                    "priority": priority,
                    "category": "baggage",
                    "title": f"{bag['action'].title()} bag {bag['tag_number']}",
                    "description": bag["reason"],
                    "target_id": bag["baggage_id"],
                    "recommended_action": {
                        "type": f"baggage_{bag['action']}",
                        "baggage_id": bag["baggage_id"],
                        "target_flight_id": bag["target_flight_id"],
                        "hold_airport": bag["hold_airport"],
                    },
                    "estimated_impact": "Prevents misrouted baggage and aligns bags with passenger PNR",
                }
            )
            priority += 1

    # 5. Downstream flight schedule updates
    for ds in delay_f.get("downstream_flights", []):
        actions.append(
            {
                "priority": priority,
                "category": "flight",
                "title": f"Update downstream flight {ds['flight_number']} ({ds['projected_status']})",
                "description": (
                    f"Propagated delay {ds['propagated_delay_minutes']}m on rotation "
                    f"{ds['origin_code']}->{ds['destination_code']}."
                ),
                "target_id": ds["flight_id"],
                "recommended_action": {
                    "type": "update_downstream_flight",
                    "flight_id": ds["flight_id"],
                    "propagated_delay_minutes": ds["propagated_delay_minutes"],
                    "projected_status": ds["projected_status"],
                },
                "estimated_impact": "Synchronizes rotation schedule across stations",
            }
        )
        priority += 1

    # 6. Always include passenger WhatsApp + QR notification step (gated by operator approval)
    actions.append(
        {
            "priority": priority,
            "category": "notification",
            "title": f"Dispatch WhatsApp & QR check-in alerts for {state['flight_number']}",
            "description": (
                f"Notify {pax_f.get('affected_count', 0)} passenger(s) via Twilio WhatsApp Sandbox "
                f"with updated itinerary and QR check-in links upon operator approval."
            ),
            "target_id": state["flight_id"],
            "recommended_action": {
                "type": "send_whatsapp_notifications",
                "flight_id": state["flight_id"],
            },
            "estimated_impact": "Reduces gate queue congestion and keeps passengers informed",
        }
    )

    executive_summary = (
        f"Recovery plan for {state['flight_number']} ({state['disruption_type']}, "
        f"severity={delay_f['severity']}): {crew_f.get('violation_count', 0)} crew FDTL issue(s), "
        f"{gate_f.get('conflict_count', 0)} gate conflict(s), "
        f"{pax_f.get('rebooking_needed_count', 0)} passenger rebooking(s), "
        f"and {bag_f.get('reroute_count', 0) + bag_f.get('hold_count', 0)} baggage action(s)."
    )

    return {
        "disruption_id": state["disruption_id"],
        "flight_number": state["flight_number"],
        "overall_severity": delay_f["severity"],
        "executive_summary": executive_summary,
        "prioritized_actions": actions,
        "passenger_communications_summary": (
            f"WhatsApp notifications with QR check-in links prepared for "
            f"{pax_f.get('affected_count', 0)} affected passenger(s)."
        ),
        "requires_operator_approval": True,
    }


def synthesize_resolution(
    state: DisruptionState,
    llm_client: GroqResilientClient,
) -> tuple[RecoveryPlanSchema, str, str, list[str]]:
    """Use Groq Llama 3.3 (with retry -> fallback model -> rule-based) to prioritize recovery plan."""
    baseline = build_rule_based_plan(state)

    system_prompt = (
        "You are AeroNexus's Chief Airline Operations Resolution Agent. "
        "Synthesize deterministic agent findings into a prioritized JSON recovery plan. "
        "You MUST respond with raw JSON matching this exact schema:\n"
        "{\n"
        '  "disruption_id": int,\n'
        '  "flight_number": str,\n'
        '  "overall_severity": "low"|"medium"|"high"|"critical",\n'
        '  "executive_summary": str,\n'
        '  "prioritized_actions": [\n'
        "    {\n"
        '      "priority": int (1..50),\n'
        '      "category": "flight"|"passenger"|"gate"|"baggage"|"crew"|"notification",\n'
        '      "title": str,\n'
        '      "description": str,\n'
        '      "target_id": int|str|null,\n'
        '      "recommended_action": object,\n'
        '      "estimated_impact": str\n'
        "    }\n"
        "  ],\n"
        '  "passenger_communications_summary": str,\n'
        '  "requires_operator_approval": true\n'
        "}\n"
        "Preserve all target_id and recommended_action objects from the deterministic candidate actions, "
        "and prioritize safety/FDTL crew swaps and gate conflicts before passenger rebooking and notifications."
    )

    user_prompt = json.dumps(
        {
            "disruption": {
                "disruption_id": state["disruption_id"],
                "flight_number": state["flight_number"],
                "disruption_type": state["disruption_type"],
                "cause": state["cause"],
                "delay_minutes": state.get("delay_minutes", 0),
                "diversion_airport_code": state.get("diversion_airport_code"),
            },
            "findings_summary": {
                "flight_delay": state["flight_delay_findings"],
                "passenger": state["passenger_findings"],
                "gate": state["gate_findings"],
                "baggage": state["baggage_findings"],
                "crew": state["crew_findings"],
            },
            "deterministic_candidate_plan": baseline,
        },
        default=str,
    )

    return llm_client.generate_validated_json(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        schema_cls=RecoveryPlanSchema,
        rule_based_builder=lambda: baseline,
    )


def make_resolution_node(llm_client: GroqResilientClient):
    def resolution_node(state: DisruptionState) -> dict[str, Any]:
        plan_model, model_used, fallback_tier, errors = synthesize_resolution(state, llm_client)
        trace = list(state.get("agent_trace", []))
        trace.append("resolution")
        return {
            "resolution_plan": plan_model.model_dump(),
            "model_used": model_used,
            "fallback_tier": fallback_tier,
            "llm_errors": errors,
            "agent_trace": trace,
        }

    return resolution_node
