"""Phase 2 tests: Deterministic rules and individual checks for all 6 agents."""

from __future__ import annotations

from aeronexus.agents.baggage import analyze_baggage
from aeronexus.agents.crew import analyze_crew
from aeronexus.agents.flight_delay import analyze_flight_delay
from aeronexus.agents.gate import analyze_gates
from aeronexus.agents.llm_client import GroqResilientClient
from aeronexus.agents.passenger import analyze_passengers
from aeronexus.agents.resolution import build_rule_based_plan, synthesize_resolution
from aeronexus.agents.state import RecoveryPlanSchema
from aeronexus.models import Flight


def test_agent1_flight_delay_downstream_propagation(app):
    an101 = Flight.query.filter_by(flight_number="AN101").first()
    res = analyze_flight_delay(an101, "delay", "ATC slot congestion", delay_minutes=90)
    assert res["severity"] == "high"
    assert len(res["downstream_flights"]) == 1
    ds = res["downstream_flights"][0]
    assert ds["flight_number"] == "AN102"
    # AN101 scheduled arr +2h25 + 90m = +3h55; +35m turnaround = +4h30; AN102 dep +3h15 => 75m delay
    assert ds["propagated_delay_minutes"] == 75
    assert ds["projected_status"] == "delayed"


def test_agent2_passenger_missed_connection_and_rebooking(app):
    an101 = Flight.query.filter_by(flight_number="AN101").first()
    delay_f = analyze_flight_delay(an101, "delay", "Weather holding", delay_minutes=90)
    pax_f = analyze_passengers(an101, delay_f, min_connection_minutes=45)

    assert pax_f["affected_count"] == 5
    # 3 passengers on AN101 connect to AN201 (BOM->VTZ) and miss the 45m connection
    assert pax_f["missed_connection_count"] == 3
    assert pax_f["rebooking_needed_count"] == 3
    eligible_rebookings = [r for r in pax_f["rebooking_options"] if r["eligible"]]
    assert len(eligible_rebookings) == 3
    assert all(r["recommended_flight_number"] == "AN203" for r in eligible_rebookings)


def test_agent3_gate_conflict_and_reassignment(app):
    an101 = Flight.query.filter_by(flight_number="AN101").first()
    # Delaying AN101 by 90m shifts its HYD-A1 window to overlap AN701 (at +2h15 on HYD-A1)
    delay_f = analyze_flight_delay(an101, "delay", "Technical check", delay_minutes=90)
    gate_f = analyze_gates(an101, delay_f)

    assert gate_f["conflict_count"] >= 1
    hyd_conflict = next(c for c in gate_f["conflicts"] if c["flight_number"] == "AN101")
    assert hyd_conflict["current_gate_code"] == "A1"

    hyd_reassign = next(r for r in gate_f["reassignments"] if r["flight_number"] == "AN101")
    assert hyd_reassign["resolved"] is True
    assert hyd_reassign["to_gate_code"] in {"A2", "A3", "B1", "B2"}
    assert hyd_reassign["to_gate_code"] != "A1"


def test_agent4_baggage_reroute_and_hold(app):
    an101 = Flight.query.filter_by(flight_number="AN101").first()
    delay_f = analyze_flight_delay(an101, "delay", "Weather", delay_minutes=90)
    pax_f = analyze_passengers(an101, delay_f, min_connection_minutes=45)
    bag_f = analyze_baggage(an101, delay_f, pax_f)

    assert bag_f["total_bags_checked"] == 4
    assert bag_f["reroute_count"] == 3  # 3 connecting bags rebooked onto AN203

    # Also verify cancellation puts bags on hold when no rebooking or diversion occurs
    cancel_f = analyze_flight_delay(an101, "diversion", "Fog at BOM", delay_minutes=0, diversion_airport_code="HYD")
    cancel_bag = analyze_baggage(an101, cancel_f, {"rebooking_options": [], "missed_connections": []})
    assert cancel_bag["hold_count"] == 4


def test_agent5_crew_configurable_fdtl_and_standby_replacement(app):
    an101 = Flight.query.filter_by(flight_number="AN101").first()
    delay_f = analyze_flight_delay(an101, "delay", "ATC delay", delay_minutes=90)

    # Strict limit (10.0h): Captain has 8.8h logged + 1.5h delay + 1.42h leg = 11.72h -> violation!
    strict_res = analyze_crew(
        an101,
        delay_f,
        fdtl_limits={"max_duty_hours": 10.0, "max_flight_hours": 8.0, "min_rest_hours": 12.0},
    )
    assert strict_res["violation_count"] >= 1
    cap_rep = next(r for r in strict_res["replacements"] if r["role"] == "captain")
    assert cap_rep["resolved"] is True
    assert "Siddharth Kapoor" in cap_rep["replacement_crew_name"]

    # Relaxed configurable limit (14.0h): no duty-time violation
    relaxed_res = analyze_crew(
        an101,
        delay_f,
        fdtl_limits={"max_duty_hours": 14.0, "max_flight_hours": 12.0, "min_rest_hours": 10.0},
    )
    assert relaxed_res["violation_count"] == 0


def test_agent6_resolution_schema_and_rule_fallback(app):
    an101 = Flight.query.filter_by(flight_number="AN101").first()
    delay_f = analyze_flight_delay(an101, "delay", "ATC delay", delay_minutes=90)
    pax_f = analyze_passengers(an101, delay_f, min_connection_minutes=45)
    gate_f = analyze_gates(an101, delay_f)
    bag_f = analyze_baggage(an101, delay_f, pax_f)
    crew_f = analyze_crew(an101, delay_f, {"max_duty_hours": 10.0, "max_flight_hours": 8.0, "min_rest_hours": 12.0})

    state = {
        "disruption_id": 1,
        "flight_id": an101.id,
        "flight_number": an101.flight_number,
        "disruption_type": "delay",
        "cause": "ATC delay",
        "delay_minutes": 90,
        "diversion_airport_code": None,
        "flight_delay_findings": delay_f,
        "passenger_findings": pax_f,
        "gate_findings": gate_f,
        "baggage_findings": bag_f,
        "crew_findings": crew_f,
    }
    raw_plan = build_rule_based_plan(state)
    validated = RecoveryPlanSchema.model_validate(raw_plan)
    assert validated.requires_operator_approval is True
    assert validated.overall_severity == "high"
    assert len(validated.prioritized_actions) >= 5

    plan_model, model_used, fallback_tier, _ = synthesize_resolution(
        state, GroqResilientClient(api_key="")
    )
    assert fallback_tier == "rule_based"
    assert model_used == "deterministic-rule-engine"
    assert plan_model.requires_operator_approval is True
