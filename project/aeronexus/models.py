"""SQLAlchemy digital-twin data models for AeroNexus."""

from __future__ import annotations

from datetime import datetime, timezone

from flask_login import UserMixin
from sqlalchemy import Boolean, DateTime, Float, ForeignKey, Integer, String, Text, inspect, text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from werkzeug.security import check_password_hash, generate_password_hash

from aeronexus.extensions import db


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Airport(db.Model):
    __tablename__ = "airports"

    code: Mapped[str] = mapped_column(String(8), primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    city: Mapped[str] = mapped_column(String(80), nullable=False)
    latitude: Mapped[float] = mapped_column(Float, nullable=False)
    longitude: Mapped[float] = mapped_column(Float, nullable=False)
    terminals: Mapped[str] = mapped_column(String(64), default="T1", nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    def to_dict(self) -> dict:
        return {
            "code": self.code,
            "name": self.name,
            "city": self.city,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "terminals": self.terminals.split(","),
            "is_simulated": self.is_simulated,
        }


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(120), unique=True, nullable=False, index=True)
    username: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True, index=True)
    phone_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    role: Mapped[str] = mapped_column(String(24), default="user", nullable=False, index=True)
    active_flag: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    reset_token: Mapped[str | None] = mapped_column(String(128), nullable=True, index=True)
    reset_token_expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    @property
    def is_active(self) -> bool:
        return self.active_flag

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "username": self.username,
            "phone_number": self.phone_number,
            "role": self.role,
            "is_active": self.active_flag,
            "created_at": self.created_at.isoformat(),
        }


class Operator(db.Model):
    __tablename__ = "operators"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(32), default="ops_controller", nullable=False)
    password_hash: Mapped[str] = mapped_column(String(255), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return check_password_hash(self.password_hash, raw_password)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "username": self.username,
            "full_name": self.full_name,
            "role": self.role,
        }


class Gate(db.Model):
    __tablename__ = "gates"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    airport_code: Mapped[str] = mapped_column(
        String(8), ForeignKey("airports.code"), nullable=False, index=True
    )
    gate_code: Mapped[str] = mapped_column(String(16), nullable=False)
    terminal: Mapped[str] = mapped_column(String(16), default="T1", nullable=False)
    size_category: Mapped[str] = mapped_column(String(24), default="narrowbody", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="available", nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "airport_code": self.airport_code,
            "gate_code": self.gate_code,
            "terminal": self.terminal,
            "size_category": self.size_category,
            "status": self.status,
            "is_simulated": self.is_simulated,
        }


class Flight(db.Model):
    __tablename__ = "flights"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    flight_number: Mapped[str] = mapped_column(String(16), unique=True, nullable=False, index=True)
    airline: Mapped[str] = mapped_column(String(64), default="AeroNexus Air", nullable=False)
    origin_code: Mapped[str] = mapped_column(
        String(8), ForeignKey("airports.code"), nullable=False, index=True
    )
    destination_code: Mapped[str] = mapped_column(
        String(8), ForeignKey("airports.code"), nullable=False, index=True
    )
    aircraft_type: Mapped[str] = mapped_column(String(32), default="A320neo", nullable=False)
    aircraft_size: Mapped[str] = mapped_column(String(24), default="narrowbody", nullable=False)
    aircraft_reg: Mapped[str] = mapped_column(String(16), nullable=False)
    icao24: Mapped[str] = mapped_column(String(16), nullable=False)
    scheduled_dep: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    scheduled_arr: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    estimated_dep: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    estimated_arr: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="scheduled", nullable=False)
    delay_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    diversion_airport_code: Mapped[str | None] = mapped_column(
        String(8), ForeignKey("airports.code"), nullable=True
    )
    gate_id: Mapped[int | None] = mapped_column(Integer, ForeignKey("gates.id"), nullable=True)
    previous_flight_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("flights.id"), nullable=True
    )
    seat_capacity: Mapped[int] = mapped_column(Integer, default=180, nullable=False)
    seats_booked: Mapped[int] = mapped_column(Integer, default=140, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    gate = relationship("Gate", foreign_keys=[gate_id], lazy="joined")
    previous_flight = relationship("Flight", remote_side=[id], uselist=False)

    @property
    def seats_available(self) -> int:
        return max(0, self.seat_capacity - self.seats_booked)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "flight_number": self.flight_number,
            "airline": self.airline,
            "origin_code": self.origin_code,
            "destination_code": self.destination_code,
            "aircraft_type": self.aircraft_type,
            "aircraft_size": self.aircraft_size,
            "aircraft_reg": self.aircraft_reg,
            "icao24": self.icao24,
            "scheduled_dep": self.scheduled_dep.isoformat(),
            "scheduled_arr": self.scheduled_arr.isoformat(),
            "estimated_dep": self.estimated_dep.isoformat(),
            "estimated_arr": self.estimated_arr.isoformat(),
            "status": self.status,
            "delay_minutes": self.delay_minutes,
            "diversion_airport_code": self.diversion_airport_code,
            "gate_id": self.gate_id,
            "gate_code": self.gate.gate_code if self.gate else None,
            "previous_flight_id": self.previous_flight_id,
            "seat_capacity": self.seat_capacity,
            "seats_booked": self.seats_booked,
            "seats_available": self.seats_available,
            "is_simulated": self.is_simulated,
            "data_tag": "SIMULATED" if self.is_simulated else "LIVE",
        }


class Passenger(db.Model):
    __tablename__ = "passengers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    email: Mapped[str] = mapped_column(String(120), nullable=False)
    whatsapp_number: Mapped[str] = mapped_column(String(32), nullable=False)
    loyalty_tier: Mapped[str] = mapped_column(String(24), default="standard", nullable=False)
    special_assistance: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "full_name": self.full_name,
            "email": self.email,
            "whatsapp_number": self.whatsapp_number,
            "loyalty_tier": self.loyalty_tier,
            "special_assistance": self.special_assistance,
            "is_simulated": self.is_simulated,
        }


class Booking(db.Model):
    __tablename__ = "bookings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    pnr: Mapped[str] = mapped_column(String(12), unique=True, nullable=False, index=True)
    passenger_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("passengers.id"), nullable=False, index=True
    )
    flight_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("flights.id"), nullable=False, index=True
    )
    connecting_flight_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("flights.id"), nullable=True
    )
    rebooked_flight_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("flights.id"), nullable=True
    )
    seat_number: Mapped[str] = mapped_column(String(8), nullable=False)
    cabin_class: Mapped[str] = mapped_column(String(24), default="Economy", nullable=False)
    booking_status: Mapped[str] = mapped_column(String(24), default="confirmed", nullable=False)
    checkin_token: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    passenger = relationship("Passenger", lazy="joined")
    flight = relationship("Flight", foreign_keys=[flight_id], lazy="joined")
    connecting_flight = relationship("Flight", foreign_keys=[connecting_flight_id], lazy="joined")
    rebooked_flight = relationship("Flight", foreign_keys=[rebooked_flight_id], lazy="joined")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "pnr": self.pnr,
            "passenger_id": self.passenger_id,
            "passenger_name": self.passenger.full_name if self.passenger else None,
            "loyalty_tier": self.passenger.loyalty_tier if self.passenger else None,
            "flight_id": self.flight_id,
            "flight_number": self.flight.flight_number if self.flight else None,
            "connecting_flight_id": self.connecting_flight_id,
            "connecting_flight_number": (
                self.connecting_flight.flight_number if self.connecting_flight else None
            ),
            "rebooked_flight_id": self.rebooked_flight_id,
            "rebooked_flight_number": (
                self.rebooked_flight.flight_number if self.rebooked_flight else None
            ),
            "seat_number": self.seat_number,
            "cabin_class": self.cabin_class,
            "booking_status": self.booking_status,
            "checkin_token": self.checkin_token,
            "is_simulated": self.is_simulated,
        }


class Baggage(db.Model):
    __tablename__ = "baggage"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tag_number: Mapped[str] = mapped_column(String(24), unique=True, nullable=False, index=True)
    booking_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("bookings.id"), nullable=False, index=True
    )
    passenger_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("passengers.id"), nullable=False
    )
    current_flight_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("flights.id"), nullable=False, index=True
    )
    target_flight_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("flights.id"), nullable=True
    )
    weight_kg: Mapped[float] = mapped_column(Float, default=18.5, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="checked", nullable=False)
    location_airport_code: Mapped[str] = mapped_column(
        String(8), ForeignKey("airports.code"), nullable=False
    )
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    booking = relationship("Booking", lazy="joined")
    passenger = relationship("Passenger", lazy="joined")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "tag_number": self.tag_number,
            "booking_id": self.booking_id,
            "pnr": self.booking.pnr if self.booking else None,
            "passenger_id": self.passenger_id,
            "passenger_name": self.passenger.full_name if self.passenger else None,
            "current_flight_id": self.current_flight_id,
            "target_flight_id": self.target_flight_id,
            "weight_kg": self.weight_kg,
            "status": self.status,
            "location_airport_code": self.location_airport_code,
            "is_simulated": self.is_simulated,
        }


class CrewMember(db.Model):
    __tablename__ = "crew"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    employee_id: Mapped[str] = mapped_column(String(24), unique=True, nullable=False)
    full_name: Mapped[str] = mapped_column(String(120), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    base_airport_code: Mapped[str] = mapped_column(
        String(8), ForeignKey("airports.code"), nullable=False, index=True
    )
    assigned_flight_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("flights.id"), nullable=True, index=True
    )
    duty_start_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duty_hours_logged: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    flight_hours_logged: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    rest_hours_since_last: Mapped[float] = mapped_column(Float, default=14.0, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="on_duty", nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "employee_id": self.employee_id,
            "full_name": self.full_name,
            "role": self.role,
            "base_airport_code": self.base_airport_code,
            "assigned_flight_id": self.assigned_flight_id,
            "duty_start_at": self.duty_start_at.isoformat() if self.duty_start_at else None,
            "duty_hours_logged": self.duty_hours_logged,
            "flight_hours_logged": self.flight_hours_logged,
            "rest_hours_since_last": self.rest_hours_since_last,
            "status": self.status,
            "is_simulated": self.is_simulated,
        }


class Disruption(db.Model):
    __tablename__ = "disruptions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    flight_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("flights.id"), nullable=False, index=True
    )
    disruption_type: Mapped[str] = mapped_column(String(24), nullable=False)
    cause: Mapped[str] = mapped_column(String(255), nullable=False)
    delay_minutes: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    diversion_airport_code: Mapped[str | None] = mapped_column(
        String(8), ForeignKey("airports.code"), nullable=True
    )
    severity: Mapped[str] = mapped_column(String(24), default="medium", nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="plan_pending", nullable=False)
    created_by: Mapped[str] = mapped_column(String(64), default="ops_admin", nullable=False)
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    is_simulated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    flight = relationship("Flight", lazy="joined")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "flight_id": self.flight_id,
            "flight_number": self.flight.flight_number if self.flight else None,
            "disruption_type": self.disruption_type,
            "cause": self.cause,
            "delay_minutes": self.delay_minutes,
            "diversion_airport_code": self.diversion_airport_code,
            "severity": self.severity,
            "status": self.status,
            "created_by": self.created_by,
            "user_id": self.user_id,
            "created_at": self.created_at.isoformat(),
            "is_simulated": self.is_simulated,
        }


class RecoveryPlan(db.Model):
    __tablename__ = "recovery_plans"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    disruption_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("disruptions.id"), nullable=False, index=True
    )
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True, index=True
    )
    summary: Mapped[str] = mapped_column(Text, nullable=False)
    plan_json: Mapped[str] = mapped_column(Text, nullable=False)
    agent_findings_json: Mapped[str] = mapped_column(Text, nullable=False)
    model_used: Mapped[str] = mapped_column(String(64), nullable=False)
    fallback_tier: Mapped[str] = mapped_column(String(32), nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending_approval", nullable=False)
    approved_by: Mapped[str | None] = mapped_column(String(64), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    rejection_reason: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    disruption = relationship("Disruption", lazy="joined")

    def to_dict(self) -> dict:
        import json

        return {
            "id": self.id,
            "disruption_id": self.disruption_id,
            "flight_number": (
                self.disruption.flight.flight_number
                if self.disruption and self.disruption.flight
                else None
            ),
            "summary": self.summary,
            "plan": json.loads(self.plan_json),
            "agent_findings": json.loads(self.agent_findings_json),
            "model_used": self.model_used,
            "fallback_tier": self.fallback_tier,
            "status": self.status,
            "approved_by": self.approved_by,
            "approved_at": self.approved_at.isoformat() if self.approved_at else None,
            "executed_at": self.executed_at.isoformat() if self.executed_at else None,
            "rejection_reason": self.rejection_reason,
            "created_at": self.created_at.isoformat(),
        }


class Notification(db.Model):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    disruption_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("disruptions.id"), nullable=False, index=True
    )
    recovery_plan_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("recovery_plans.id"), nullable=False, index=True
    )
    passenger_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("passengers.id"), nullable=False, index=True
    )
    booking_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("bookings.id"), nullable=True
    )
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True, index=True
    )
    channel: Mapped[str] = mapped_column(String(24), default="whatsapp", nullable=False)
    recipient: Mapped[str] = mapped_column(String(64), nullable=False)
    subject: Mapped[str] = mapped_column(String(160), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    checkin_url: Mapped[str | None] = mapped_column(String(255), nullable=True)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    provider_sid: Mapped[str | None] = mapped_column(String(64), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    passenger = relationship("Passenger", lazy="joined")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "disruption_id": self.disruption_id,
            "recovery_plan_id": self.recovery_plan_id,
            "passenger_id": self.passenger_id,
            "passenger_name": self.passenger.full_name if self.passenger else None,
            "booking_id": self.booking_id,
            "user_id": self.user_id,
            "channel": self.channel,
            "recipient": self.recipient,
            "subject": self.subject,
            "body": self.body,
            "checkin_url": self.checkin_url,
            "status": self.status,
            "provider_sid": self.provider_sid,
            "error_message": self.error_message,
            "created_at": self.created_at.isoformat(),
            "sent_at": self.sent_at.isoformat() if self.sent_at else None,
        }


class AuditLog(db.Model):
    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True, index=True
    )
    action: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    entity_type: Mapped[str] = mapped_column(String(32), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=False)
    details_json: Mapped[str] = mapped_column(Text, default="{}", nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)

    def to_dict(self) -> dict:
        import json

        return {
            "id": self.id,
            "actor": self.actor,
            "user_id": self.user_id,
            "action": self.action,
            "entity_type": self.entity_type,
            "entity_id": self.entity_id,
            "details": json.loads(self.details_json),
            "created_at": self.created_at.isoformat(),
        }


class AssistanceRequest(db.Model):
    __tablename__ = "assistance_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=False, index=True
    )
    booking_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("bookings.id"), nullable=True
    )
    pnr: Mapped[str | None] = mapped_column(String(16), nullable=True)
    request_type: Mapped[str] = mapped_column(String(32), nullable=False)
    target_flight_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("flights.id"), nullable=True
    )
    notes: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(24), default="pending", nullable=False)
    handled_by_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utc_now, onupdate=utc_now, nullable=False
    )

    user = relationship("User", foreign_keys=[user_id], lazy="joined")
    booking = relationship("Booking", lazy="joined")
    target_flight = relationship("Flight", foreign_keys=[target_flight_id], lazy="joined")

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "user_id": self.user_id,
            "user_name": self.user.name if self.user else None,
            "user_email": self.user.email if self.user else None,
            "booking_id": self.booking_id,
            "pnr": self.pnr or (self.booking.pnr if self.booking else None),
            "request_type": self.request_type,
            "target_flight_id": self.target_flight_id,
            "target_flight_number": (
                self.target_flight.flight_number if self.target_flight else None
            ),
            "notes": self.notes,
            "status": self.status,
            "handled_by_user_id": self.handled_by_user_id,
            "created_at": self.created_at.isoformat(),
            "updated_at": self.updated_at.isoformat(),
        }


def ensure_schema_updates(engine) -> None:
    """Safely add new nullable user_id columns to existing databases without dropping data."""
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    for table_name in ("disruptions", "recovery_plans", "notifications", "audit_logs"):
        if table_name not in existing_tables:
            continue
        cols = {c["name"] for c in inspector.get_columns(table_name)}
        if "user_id" not in cols:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN user_id INTEGER"))
