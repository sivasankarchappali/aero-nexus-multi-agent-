"""Shared typed state and Pydantic schemas for AeroNexus LangGraph agents."""

from __future__ import annotations

from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field, field_validator


class ActionItem(BaseModel):
    """Single prioritized recovery action recommended to the operator."""

    priority: int = Field(..., ge=1, le=50)
    category: Literal["flight", "passenger", "gate", "baggage", "crew", "notification"]
    title: str = Field(..., min_length=3, max_length=140)
    description: str = Field(..., min_length=5, max_length=600)
    target_id: str | int | None = None
    recommended_action: dict[str, Any] = Field(default_factory=dict)
    estimated_impact: str = Field(..., min_length=2, max_length=240)


class RecoveryPlanSchema(BaseModel):
    """Strict schema that the Resolution Agent JSON output must satisfy."""

    disruption_id: int
    flight_number: str
    overall_severity: Literal["low", "medium", "high", "critical"]
    executive_summary: str = Field(..., min_length=10, max_length=1000)
    prioritized_actions: list[ActionItem] = Field(..., min_length=1)
    passenger_communications_summary: str = Field(..., min_length=5, max_length=600)
    requires_operator_approval: Literal[True] = True

    @field_validator("prioritized_actions")
    @classmethod
    def ensure_sorted_priorities(cls, items: list[ActionItem]) -> list[ActionItem]:
        return sorted(items, key=lambda x: x.priority)


class DisruptionState(TypedDict, total=False):
    """Sequential shared state passed across all 6 LangGraph agents."""

    disruption_id: int
    flight_id: int
    flight_number: str
    disruption_type: str
    cause: str
    delay_minutes: int
    diversion_airport_code: str | None
    config_limits: dict[str, Any]
    flight_delay_findings: dict[str, Any]
    passenger_findings: dict[str, Any]
    gate_findings: dict[str, Any]
    baggage_findings: dict[str, Any]
    crew_findings: dict[str, Any]
    resolution_plan: dict[str, Any]
    model_used: str
    fallback_tier: str
    llm_errors: list[str]
    agent_trace: list[str]
