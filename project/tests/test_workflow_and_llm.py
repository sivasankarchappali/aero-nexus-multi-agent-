"""Phase 3 tests: Full sequential LangGraph workflow & Groq retry/fallback/rule-based chains."""

from __future__ import annotations

import json
from types import SimpleNamespace

from aeronexus.agents.llm_client import GroqResilientClient
from aeronexus.agents.workflow import run_disruption_recovery
from aeronexus.extensions import db
from aeronexus.models import Baggage, Booking, CrewMember, Flight, Notification, RecoveryPlan


def _fake_chat_response(content: str):
    return SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
    )


def _valid_resolution_json(disruption_id: int, flight_number: str) -> str:
    return json.dumps(
        {
            "disruption_id": disruption_id,
            "flight_number": flight_number,
            "overall_severity": "high",
            "executive_summary": f"Groq synthesized plan for {flight_number} delay recovery.",
            "prioritized_actions": [
                {
                    "priority": 1,
                    "category": "crew",
                    "title": "Swap fatigued captain",
                    "description": "Assign rested standby captain at HYD before departure.",
                    "target_id": 1,
                    "recommended_action": {"type": "crew_swap"},
                    "estimated_impact": "Restores FDTL compliance",
                },
                {
                    "priority": 2,
                    "category": "notification",
                    "title": "Notify passengers",
                    "description": "Send WhatsApp and QR check-in links after operator approval.",
                    "target_id": 1,
                    "recommended_action": {"type": "send_whatsapp_notifications"},
                    "estimated_impact": "Informs all affected passengers",
                },
            ],
            "passenger_communications_summary": "Prepared WhatsApp alerts with QR check-in links.",
            "requires_operator_approval": True,
        }
    )


def test_full_sequential_workflow_with_rule_based_fallback_and_approval_gate(app):
    an101 = Flight.query.filter_by(flight_number="AN101").first()
    disruption, plan, state = run_disruption_recovery(
        flight_id=an101.id,
        disruption_type="delay",
        cause="Thunderstorm cell over HYD",
        delay_minutes=90,
        actor="ops_admin",
        llm_client=GroqResilientClient(api_key=""),
    )

    assert state["agent_trace"] == [
        "flight_delay",
        "passenger",
        "gate",
        "baggage",
        "crew",
        "resolution",
    ]
    assert plan.status == "pending_approval"
    assert plan.fallback_tier == "rule_based"
    assert disruption.status == "plan_pending"

    # Approval gate check: nothing executed and no messages sent yet!
    assert Notification.query.count() == 0
    assert Booking.query.filter_by(booking_status="rebooked").count() == 0
    assert Baggage.query.filter_by(status="rerouted").count() == 0
    assert CrewMember.query.filter_by(employee_id="CRW-HYD-11").first().assigned_flight_id is None


def test_groq_invalid_json_retry_succeeds(app):
    an101 = Flight.query.filter_by(flight_number="AN101").first()
    calls: list[str] = []

    class FakeCompletions:
        def create(self, model, temperature, messages):
            calls.append(model)
            # First 5 calls are agent summaries; call 6 is primary resolution (invalid JSON);
            # call 7 is primary retry (valid JSON)
            if len(calls) <= 5:
                return _fake_chat_response("Concise operational summary.")
            if len(calls) == 6:
                return _fake_chat_response("{not-valid-json")
            return _fake_chat_response(_valid_resolution_json(1, "AN101"))

    fake_factory = lambda key, timeout: SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions())
    )
    client = GroqResilientClient(
        api_key="test-key",
        primary_model="llama-3.3-70b-versatile",
        fallback_model="llama-3.1-8b-instant",
        client_factory=fake_factory,
    )
    _, plan, _ = run_disruption_recovery(
        flight_id=an101.id,
        disruption_type="delay",
        cause="Runway inspection",
        delay_minutes=90,
        llm_client=client,
    )
    assert plan.fallback_tier == "groq_primary_retry"
    assert plan.model_used == "llama-3.3-70b-versatile"


def test_groq_primary_failure_uses_fallback_model(app):
    an101 = Flight.query.filter_by(flight_number="AN101").first()

    class FakeCompletions:
        def create(self, model, temperature, messages):
            if model == "llama-3.3-70b-versatile":
                raise RuntimeError("Groq 503 primary unavailable")
            # Fallback model returns valid JSON for resolution or text for summaries
            if "Chief Airline Operations Resolution Agent" in messages[0]["content"]:
                return _fake_chat_response(_valid_resolution_json(1, "AN101"))
            return _fake_chat_response("Fallback summary.")

    fake_factory = lambda key, timeout: SimpleNamespace(
        chat=SimpleNamespace(completions=FakeCompletions())
    )
    client = GroqResilientClient(
        api_key="test-key",
        primary_model="llama-3.3-70b-versatile",
        fallback_model="llama-3.1-8b-instant",
        client_factory=fake_factory,
    )
    _, plan, _ = run_disruption_recovery(
        flight_id=an101.id,
        disruption_type="delay",
        cause="ATC slot hold",
        delay_minutes=90,
        llm_client=client,
    )
    assert plan.fallback_tier == "groq_fallback"
    assert plan.model_used == "llama-3.1-8b-instant"


def test_groq_total_outage_falls_back_to_rule_based_plan(app):
    an101 = Flight.query.filter_by(flight_number="AN101").first()

    class BrokenCompletions:
        def create(self, model, temperature, messages):
            raise TimeoutError("Groq API timed out")

    fake_factory = lambda key, timeout: SimpleNamespace(
        chat=SimpleNamespace(completions=BrokenCompletions())
    )
    client = GroqResilientClient(api_key="test-key", client_factory=fake_factory)
    _, plan, _ = run_disruption_recovery(
        flight_id=an101.id,
        disruption_type="cancellation",
        cause="Hydraulic fault",
        llm_client=client,
    )
    assert plan.fallback_tier == "rule_based"
    assert plan.model_used == "deterministic-rule-engine"
    saved = db.session.get(RecoveryPlan, plan.id)
    assert saved is not None and saved.status == "pending_approval"
