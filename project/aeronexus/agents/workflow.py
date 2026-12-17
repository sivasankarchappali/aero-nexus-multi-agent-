"""Sequential LangGraph orchestration workflow for AeroNexus recovery planning."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

from flask import current_app
from langgraph.graph import END, START, StateGraph

from aeronexus.agents.baggage import make_baggage_node
from aeronexus.agents.crew import make_crew_node
from aeronexus.agents.flight_delay import make_flight_delay_node
from aeronexus.agents.gate import make_gate_node
from aeronexus.agents.llm_client import GroqResilientClient
from aeronexus.agents.passenger import make_passenger_node
from aeronexus.agents.resolution import make_resolution_node
from aeronexus.agents.state import DisruptionState
from aeronexus.extensions import db
from aeronexus.models import Disruption, Flight, RecoveryPlan
from aeronexus.services.audit import record_audit


def build_recovery_graph(llm_client: GroqResilientClient):
    """Build and compile the sequential 6-agent LangGraph StateGraph."""
    graph = StateGraph(DisruptionState)

    graph.add_node("flight_delay", make_flight_delay_node(llm_client))
    graph.add_node("passenger", make_passenger_node(llm_client))
    graph.add_node("gate", make_gate_node(llm_client))
    graph.add_node("baggage", make_baggage_node(llm_client))
    graph.add_node("crew", make_crew_node(llm_client))
    graph.add_node("resolution", make_resolution_node(llm_client))

    graph.add_edge(START, "flight_delay")
    graph.add_edge("flight_delay", "passenger")
    graph.add_edge("passenger", "gate")
    graph.add_edge("gate", "baggage")
    graph.add_edge("baggage", "crew")
    graph.add_edge("crew", "resolution")
    graph.add_edge("resolution", END)

    return graph.compile()


def _llm_client_from_config() -> GroqResilientClient:
    cfg = current_app.config
    return GroqResilientClient(
        api_key=cfg.get("GROQ_API_KEY", ""),
        primary_model=cfg.get("GROQ_PRIMARY_MODEL", "llama-3.3-70b-versatile"),
        fallback_model=cfg.get("GROQ_FALLBACK_MODEL", "llama-3.1-8b-instant"),
        timeout_seconds=float(cfg.get("GROQ_TIMEOUT_SECONDS", 15.0)),
    )


def _validate_disruption_inputs(
    flight_id: int,
    disruption_type: str,
    delay_minutes: int,
    diversion_airport_code: str | None,
) -> tuple[Flight, str, int, str | None]:
    flight = db.session.get(Flight, flight_id)
    if flight is None:
        raise ValueError(f"Flight id={flight_id} not found")

    dtype = disruption_type.strip().lower()
    if dtype not in {"delay", "cancellation", "diversion"}:
        raise ValueError(f"Unsupported disruption_type: {disruption_type}")

    if dtype == "diversion":
        if not diversion_airport_code:
            raise ValueError("diversion_airport_code is required for diversions")
        div_code = diversion_airport_code.strip().upper()
    else:
        div_code = None

    effective_delay = max(0, int(delay_minutes)) if dtype == "delay" else 0
    return flight, dtype, effective_delay, div_code


def _config_limits() -> dict[str, Any]:
    cfg = current_app.config
    return {
        "max_duty_hours": float(cfg.get("FDTL_MAX_DUTY_HOURS", 10.0)),
        "max_flight_hours": float(cfg.get("FDTL_MAX_FLIGHT_HOURS", 8.0)),
        "min_rest_hours": float(cfg.get("FDTL_MIN_REST_HOURS", 12.0)),
        "warning_threshold_hours": float(cfg.get("FDTL_WARNING_THRESHOLD_HOURS", 1.5)),
        "min_connection_minutes": int(cfg.get("MIN_CONNECTION_MINUTES", 45)),
    }


def run_disruption_demo(
    flight_id: int,
    disruption_type: str,
    cause: str,
    delay_minutes: int = 0,
    diversion_airport_code: str | None = None,
    llm_client: GroqResilientClient | None = None,
) -> dict[str, Any]:
    """Run the 6-agent pipeline in read-only demo mode without saving or modifying anything."""
    flight, dtype, effective_delay, div_code = _validate_disruption_inputs(
        flight_id, disruption_type, delay_minutes, diversion_airport_code
    )
    initial_state: DisruptionState = {
        "disruption_id": 0,
        "flight_id": flight.id,
        "flight_number": flight.flight_number,
        "disruption_type": dtype,
        "cause": cause.strip(),
        "delay_minutes": effective_delay,
        "diversion_airport_code": div_code,
        "config_limits": _config_limits(),
        "agent_trace": [],
    }
    compiled = build_recovery_graph(llm_client or _llm_client_from_config())
    final_state: DisruptionState = compiled.invoke(initial_state)

    resolution = final_state["resolution_plan"]
    return {
        "demo_mode": True,
        "saved": False,
        "flight_number": flight.flight_number,
        "disruption_type": dtype,
        "delay_minutes": effective_delay,
        "diversion_airport_code": div_code,
        "summary": resolution["executive_summary"],
        "plan": resolution,
        "agent_findings": {
            "flight_delay": final_state["flight_delay_findings"],
            "passenger": final_state["passenger_findings"],
            "gate": final_state["gate_findings"],
            "baggage": final_state["baggage_findings"],
            "crew": final_state["crew_findings"],
            "agent_trace": final_state.get("agent_trace", []),
        },
        "model_used": final_state["model_used"],
        "fallback_tier": final_state["fallback_tier"],
        "status": "demo_only",
    }


def run_disruption_recovery(
    flight_id: int,
    disruption_type: str,
    cause: str,
    delay_minutes: int = 0,
    diversion_airport_code: str | None = None,
    actor: str = "ops_admin",
    user_id: int | None = None,
    llm_client: GroqResilientClient | None = None,
) -> tuple[Disruption, RecoveryPlan, DisruptionState]:
    """Record a disruption event and run the 6-agent pipeline without executing recovery actions."""
    flight, dtype, effective_delay, div_code = _validate_disruption_inputs(
        flight_id, disruption_type, delay_minutes, diversion_airport_code
    )

    if dtype == "delay":
        flight.status = "delayed"
        flight.delay_minutes = effective_delay
        flight.estimated_dep = flight.scheduled_dep + timedelta(minutes=effective_delay)
        flight.estimated_arr = flight.scheduled_arr + timedelta(minutes=effective_delay)
    elif dtype == "cancellation":
        flight.status = "cancelled"
        flight.delay_minutes = 0
    elif dtype == "diversion":
        flight.status = "diverted"
        flight.diversion_airport_code = div_code

    disruption = Disruption(
        flight_id=flight.id,
        disruption_type=dtype,
        cause=cause.strip(),
        delay_minutes=effective_delay,
        diversion_airport_code=div_code,
        severity="medium",
        status="plan_pending",
        created_by=actor,
        user_id=user_id,
        is_simulated=flight.is_simulated,
    )
    db.session.add(disruption)
    db.session.flush()

    initial_state: DisruptionState = {
        "disruption_id": disruption.id,
        "flight_id": flight.id,
        "flight_number": flight.flight_number,
        "disruption_type": dtype,
        "cause": cause.strip(),
        "delay_minutes": effective_delay,
        "diversion_airport_code": div_code,
        "config_limits": _config_limits(),
        "agent_trace": [],
    }

    compiled = build_recovery_graph(llm_client or _llm_client_from_config())
    final_state: DisruptionState = compiled.invoke(initial_state)

    disruption.severity = final_state["flight_delay_findings"]["severity"]
    resolution = final_state["resolution_plan"]

    agent_findings = {
        "flight_delay": final_state["flight_delay_findings"],
        "passenger": final_state["passenger_findings"],
        "gate": final_state["gate_findings"],
        "baggage": final_state["baggage_findings"],
        "crew": final_state["crew_findings"],
        "agent_trace": final_state.get("agent_trace", []),
        "llm_errors": final_state.get("llm_errors", []),
    }

    plan = RecoveryPlan(
        disruption_id=disruption.id,
        user_id=user_id,
        summary=resolution["executive_summary"],
        plan_json=json.dumps(resolution, default=str),
        agent_findings_json=json.dumps(agent_findings, default=str),
        model_used=final_state["model_used"],
        fallback_tier=final_state["fallback_tier"],
        status="pending_approval",
    )
    db.session.add(plan)
    db.session.flush()

    record_audit(
        actor=actor,
        action="disruption_simulated",
        entity_type="disruption",
        entity_id=disruption.id,
        details={
            "flight_number": flight.flight_number,
            "disruption_type": dtype,
            "delay_minutes": effective_delay,
            "diversion_airport_code": div_code,
            "severity": disruption.severity,
        },
        user_id=user_id,
    )
    record_audit(
        actor="langgraph_orchestrator",
        action="recovery_plan_generated",
        entity_type="recovery_plan",
        entity_id=plan.id,
        details={
            "disruption_id": disruption.id,
            "model_used": plan.model_used,
            "fallback_tier": plan.fallback_tier,
            "agent_trace": final_state.get("agent_trace", []),
            "status": plan.status,
        },
        user_id=user_id,
    )
    db.session.commit()

    return disruption, plan, final_state
