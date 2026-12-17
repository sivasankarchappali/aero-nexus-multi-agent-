"""Validated JSON REST API routes for AeroNexus (guest read/demo + auth-protected actions)."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from typing import Literal

from flask import Blueprint, Response, current_app, jsonify, request
from flask_login import current_user, login_required
from pydantic import BaseModel, Field, ValidationError, model_validator

from aeronexus.agents.workflow import run_disruption_demo, run_disruption_recovery
from aeronexus.config import AIRPORTS_CONFIG
from aeronexus.extensions import db
from aeronexus.integrations.cache import TTLCache
from aeronexus.integrations.opensky import OpenSkyClient
from aeronexus.integrations.schedules import FlightScheduleClient
from aeronexus.integrations.weather import WeatherClient
from aeronexus.models import (
    Airport,
    AssistanceRequest,
    AuditLog,
    Baggage,
    Booking,
    CrewMember,
    Disruption,
    Flight,
    Gate,
    Notification,
    RecoveryPlan,
    User,
)
from aeronexus.routes.auth import current_actor_label, roles_required
from aeronexus.seed import seed_database
from aeronexus.services.audit import export_audit_csv, record_audit
from aeronexus.services.checkin import generate_qr_svg
from aeronexus.services.execution import approve_and_execute_plan, reject_plan

api_bp = Blueprint("api", __name__, url_prefix="/api")

_SHARED_CACHE = TTLCache(default_ttl_seconds=120)


class SimulateDisruptionInput(BaseModel):
    flight_id: int = Field(..., ge=1)
    disruption_type: Literal["delay", "cancellation", "diversion"]
    cause: str = Field(..., min_length=3, max_length=250)
    delay_minutes: int = Field(default=0, ge=0, le=1440)
    diversion_airport_code: str | None = Field(default=None, max_length=8)

    @model_validator(mode="after")
    def check_diversion_airport(self):
        if self.disruption_type == "diversion":
            if not self.diversion_airport_code:
                raise ValueError("diversion_airport_code is required when disruption_type is diversion")
            code = self.diversion_airport_code.strip().upper()
            if code not in AIRPORTS_CONFIG:
                raise ValueError(f"Unsupported diversion airport '{code}'. Allowed: HYD, BOM, VTZ")
            self.diversion_airport_code = code
        if self.disruption_type == "delay" and self.delay_minutes <= 0:
            raise ValueError("delay_minutes must be > 0 for delay disruptions")
        return self


class RejectPlanInput(BaseModel):
    reason: str = Field(..., min_length=3, max_length=250)


class ManualRebookInput(BaseModel):
    booking_id: int = Field(..., ge=1)
    target_flight_id: int = Field(..., ge=1)


class AssistanceRequestInput(BaseModel):
    pnr: str | None = Field(default=None, max_length=16)
    request_type: Literal["rebooking", "special_assistance", "baggage_help", "disruption_inquiry"]
    target_flight_id: int | None = Field(default=None, ge=1)
    notes: str = Field(..., min_length=3, max_length=500)


class RequestStatusInput(BaseModel):
    status: Literal["approved", "completed", "declined"]


class AdminUserUpdateInput(BaseModel):
    role: Literal["user", "operator", "admin"]
    is_active: bool = True


def _validation_error_response(exc: ValidationError):
    return jsonify({"error": "Validation failed", "details": exc.errors(include_context=False)}), 400


def _get_integration_clients() -> tuple[OpenSkyClient, FlightScheduleClient, WeatherClient]:
    cfg = current_app.config
    timeout = float(cfg.get("API_TIMEOUT_SECONDS", 2.5))
    ttl = int(cfg.get("API_CACHE_TTL_SECONDS", 120))
    _SHARED_CACHE.default_ttl_seconds = ttl
    opensky = OpenSkyClient(
        api_url=cfg.get("OPENSKY_API_URL", "https://opensky-network.org/api/states/all"),
        timeout_seconds=timeout,
        cache_ttl_seconds=ttl,
        cache=_SHARED_CACHE,
    )
    schedules = FlightScheduleClient(
        api_url=cfg.get("FLIGHT_SCHEDULE_API_URL", ""),
        api_key=cfg.get("FLIGHT_SCHEDULE_API_KEY", ""),
        timeout_seconds=timeout,
        cache_ttl_seconds=ttl,
        cache=_SHARED_CACHE,
    )
    weather = WeatherClient(
        api_url=cfg.get("WEATHER_API_URL", "https://api.open-meteo.com/v1/forecast"),
        timeout_seconds=timeout,
        cache_ttl_seconds=ttl,
        cache=_SHARED_CACHE,
    )
    return opensky, schedules, weather


def _is_staff() -> bool:
    return current_user.is_authenticated and current_user.role in ("operator", "admin")


@api_bp.route("/overview", methods=["GET"])
def overview():
    """Public read-only operational overview; sensitive user/audit data scoped by role."""
    opensky, schedules, weather = _get_integration_clients()
    airports = [a.to_dict() for a in Airport.query.order_by(Airport.code.asc()).all()]
    flights = [f.to_dict() for f in Flight.query.order_by(Flight.scheduled_dep.asc()).all()]

    with ThreadPoolExecutor(max_workers=7) as pool:
        tel_futures = [
            pool.submit(lambda c: (c, opensky.get_airport_telemetry(c, fallback_flights=flights)), code)
            for code in AIRPORTS_CONFIG
        ]
        wx_futures = [
            pool.submit(lambda c: (c, weather.get_airport_weather(c)), code)
            for code in AIRPORTS_CONFIG
        ]
        sched_future = pool.submit(schedules.get_schedules, None, flights)

        telemetry_by_airport = dict(f.result() for f in tel_futures)
        weather_by_airport = dict(f.result() for f in wx_futures)
        schedule_feed = sched_future.result()

    gates = [g.to_dict() for g in Gate.query.order_by(Gate.airport_code.asc(), Gate.gate_code.asc()).all()]
    crew = [c.to_dict() for c in CrewMember.query.order_by(CrewMember.base_airport_code.asc()).all()]
    disruptions = [d.to_dict() for d in Disruption.query.order_by(Disruption.id.desc()).all()]
    plans = [p.to_dict() for p in RecoveryPlan.query.order_by(RecoveryPlan.id.desc()).all()]

    rebooked_count = Booking.query.filter_by(booking_status="rebooked").count()

    # Role-scoped data (protect PII & private logs from guests and unrelated passengers)
    if _is_staff():
        bookings = [b.to_dict() for b in Booking.query.order_by(Booking.id.asc()).all()]
        baggage = [bag.to_dict() for bag in Baggage.query.order_by(Baggage.id.asc()).all()]
        notifications = [n.to_dict() for n in Notification.query.order_by(Notification.id.desc()).limit(30).all()]
        requests_list = [r.to_dict() for r in AssistanceRequest.query.order_by(AssistanceRequest.id.desc()).limit(50).all()]
        audit_logs = [a.to_dict() for a in AuditLog.query.order_by(AuditLog.id.desc()).limit(40).all()]
    elif current_user.is_authenticated:
        bookings = [
            b.to_dict()
            for b in Booking.query.order_by(Booking.id.asc()).all()
            if b.passenger
            and (
                b.passenger.email.lower() == current_user.email.lower()
                or (current_user.phone_number and current_user.phone_number in b.passenger.whatsapp_number)
            )
        ]
        baggage = []
        notifications = [
            n.to_dict()
            for n in Notification.query.filter(
                (Notification.user_id == current_user.id)
                | (
                    Notification.recipient == f"whatsapp:{current_user.phone_number}"
                    if current_user.phone_number
                    else False
                )
            )
            .order_by(Notification.id.desc())
            .limit(30)
            .all()
        ]
        requests_list = [
            r.to_dict()
            for r in AssistanceRequest.query.filter_by(user_id=current_user.id)
            .order_by(AssistanceRequest.id.desc())
            .all()
        ]
        audit_logs = []
    else:
        bookings = []
        baggage = []
        notifications = []
        requests_list = []
        audit_logs = []

    return jsonify(
        {
            "viewer": (
                current_user.to_dict()
                if current_user.is_authenticated
                else {"role": "guest", "name": "Guest Viewer"}
            ),
            "airports": airports,
            "telemetry": telemetry_by_airport,
            "weather": weather_by_airport,
            "schedule_feed_meta": {
                "source": schedule_feed["source"],
                "is_simulated": schedule_feed["is_simulated"],
            },
            "flights": flights,
            "gates": gates,
            "bookings": bookings,
            "baggage": baggage,
            "crew": crew,
            "disruptions": disruptions,
            "plans": plans,
            "notifications": notifications,
            "requests": requests_list,
            "audit_logs": audit_logs,
            "stats": {"rebooked_count": rebooked_count},
            "fdtl_limits": {
                "max_duty_hours": current_app.config["FDTL_MAX_DUTY_HOURS"],
                "max_flight_hours": current_app.config["FDTL_MAX_FLIGHT_HOURS"],
                "min_rest_hours": current_app.config["FDTL_MIN_REST_HOURS"],
                "warning_threshold_hours": current_app.config["FDTL_WARNING_THRESHOLD_HOURS"],
                "min_connection_minutes": current_app.config["MIN_CONNECTION_MINUTES"],
            },
        }
    )


@api_bp.route("/disruptions/demo", methods=["POST"])
def demo_disruption():
    """Stateless guest-accessible disruption simulator: nothing saved, nothing sent."""
    payload = request.get_json(silent=True) or {}
    try:
        data = SimulateDisruptionInput.model_validate(payload)
    except ValidationError as exc:
        return _validation_error_response(exc)

    try:
        demo_result = run_disruption_demo(
            flight_id=data.flight_id,
            disruption_type=data.disruption_type,
            cause=data.cause,
            delay_minutes=data.delay_minutes,
            diversion_airport_code=data.diversion_airport_code,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify(demo_result), 200


@api_bp.route("/disruptions/simulate", methods=["POST"])
@roles_required("operator", "admin")
def simulate_disruption():
    payload = request.get_json(silent=True) or {}
    try:
        data = SimulateDisruptionInput.model_validate(payload)
    except ValidationError as exc:
        return _validation_error_response(exc)

    try:
        disruption, plan, _ = run_disruption_recovery(
            flight_id=data.flight_id,
            disruption_type=data.disruption_type,
            cause=data.cause,
            delay_minutes=data.delay_minutes,
            diversion_airport_code=data.diversion_airport_code,
            actor=current_actor_label(),
            user_id=current_user.id,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    return jsonify({"disruption": disruption.to_dict(), "plan": plan.to_dict()}), 201


@api_bp.route("/plans/<int:plan_id>/approve", methods=["POST"])
@roles_required("operator", "admin")
def approve_plan(plan_id: int):
    dispatcher = current_app.extensions.get("notification_dispatcher")
    try:
        result = approve_and_execute_plan(
            plan_id=plan_id,
            operator_username=current_actor_label(),
            notification_dispatcher=dispatcher,
            user_id=current_user.id,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify(result), 200


@api_bp.route("/plans/<int:plan_id>/reject", methods=["POST"])
@roles_required("operator", "admin")
def reject_recovery_plan(plan_id: int):
    payload = request.get_json(silent=True) or {}
    try:
        data = RejectPlanInput.model_validate(payload)
    except ValidationError as exc:
        return _validation_error_response(exc)

    try:
        plan_dict = reject_plan(
            plan_id=plan_id,
            operator_username=current_actor_label(),
            reason=data.reason,
            user_id=current_user.id,
        )
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    return jsonify({"plan": plan_dict}), 200


@api_bp.route("/plans/<int:plan_id>/export", methods=["GET"])
@roles_required("operator", "admin")
def export_recovery_plan(plan_id: int):
    plan = db.session.get(RecoveryPlan, plan_id)
    if plan is None:
        return jsonify({"error": "Recovery plan not found"}), 404
    record_audit(
        actor=current_actor_label(),
        action="recovery_plan_exported",
        entity_type="recovery_plan",
        entity_id=plan.id,
        details={},
        user_id=current_user.id,
    )
    db.session.commit()
    return Response(
        json.dumps(plan.to_dict(), indent=2),
        mimetype="application/json",
        headers={
            "Content-Disposition": f"attachment; filename=aeronexus_plan_{plan.id}.json"
        },
    )


@api_bp.route("/rebook/manual", methods=["POST"])
@roles_required("operator", "admin")
def manual_rebook():
    payload = request.get_json(silent=True) or {}
    try:
        data = ManualRebookInput.model_validate(payload)
    except ValidationError as exc:
        return _validation_error_response(exc)

    booking = db.session.get(Booking, data.booking_id)
    target_flight = db.session.get(Flight, data.target_flight_id)
    if not booking or not target_flight:
        return jsonify({"error": "Booking or target flight not found"}), 404
    if target_flight.status in ("cancelled", "diverted"):
        return jsonify({"error": f"Flight {target_flight.flight_number} is {target_flight.status}"}), 400
    if target_flight.seats_available <= 0:
        return jsonify({"error": f"No open seats on {target_flight.flight_number}"}), 400

    booking.rebooked_flight_id = target_flight.id
    booking.booking_status = "rebooked"
    target_flight.seats_booked += 1

    record_audit(
        actor=current_actor_label(),
        action="manual_passenger_rebook",
        entity_type="booking",
        entity_id=booking.id,
        details={"pnr": booking.pnr, "target_flight": target_flight.flight_number},
        user_id=current_user.id,
    )
    db.session.commit()
    return jsonify({"booking": booking.to_dict()}), 200


@api_bp.route("/requests", methods=["GET"])
@login_required
def list_requests():
    if _is_staff():
        items = AssistanceRequest.query.order_by(AssistanceRequest.id.desc()).all()
    else:
        items = (
            AssistanceRequest.query.filter_by(user_id=current_user.id)
            .order_by(AssistanceRequest.id.desc())
            .all()
        )
    return jsonify({"requests": [r.to_dict() for r in items]}), 200


@api_bp.route("/requests", methods=["POST"])
@login_required
def create_request():
    payload = request.get_json(silent=True) or {}
    try:
        data = AssistanceRequestInput.model_validate(payload)
    except ValidationError as exc:
        return _validation_error_response(exc)

    booking = None
    clean_pnr = data.pnr.strip().upper() if data.pnr else None
    if clean_pnr:
        booking = Booking.query.filter_by(pnr=clean_pnr).first()

    if data.target_flight_id is not None and db.session.get(Flight, data.target_flight_id) is None:
        return jsonify({"error": "Selected flight was not found"}), 404

    req = AssistanceRequest(
        user_id=current_user.id,
        booking_id=booking.id if booking else None,
        pnr=clean_pnr,
        request_type=data.request_type,
        target_flight_id=data.target_flight_id,
        notes=data.notes.strip(),
        status="pending",
    )
    db.session.add(req)
    db.session.flush()
    record_audit(
        actor=current_actor_label(),
        action="assistance_request_submitted",
        entity_type="assistance_request",
        entity_id=req.id,
        details={"request_type": req.request_type, "pnr": req.pnr},
        user_id=current_user.id,
    )
    db.session.commit()
    return jsonify({"request": req.to_dict()}), 201


@api_bp.route("/requests/<int:req_id>/status", methods=["POST"])
@roles_required("operator", "admin")
def update_request_status(req_id: int):
    payload = request.get_json(silent=True) or {}
    try:
        data = RequestStatusInput.model_validate(payload)
    except ValidationError as exc:
        return _validation_error_response(exc)

    req = db.session.get(AssistanceRequest, req_id)
    if req is None:
        return jsonify({"error": "Request not found"}), 404

    req.status = data.status
    req.handled_by_user_id = current_user.id
    record_audit(
        actor=current_actor_label(),
        action="assistance_request_updated",
        entity_type="assistance_request",
        entity_id=req.id,
        details={"status": data.status},
        user_id=current_user.id,
    )
    db.session.commit()
    return jsonify({"request": req.to_dict()}), 200


@api_bp.route("/bookings/<int:booking_id>/qr", methods=["POST"])
@login_required
def generate_booking_qr(booking_id: int):
    booking = db.session.get(Booking, booking_id)
    if booking is None:
        return jsonify({"error": "Booking not found"}), 404

    if not _is_staff():
        pax = booking.passenger
        owns_booking = pax is not None and (
            pax.email.lower() == current_user.email.lower()
            or (current_user.phone_number and current_user.phone_number in pax.whatsapp_number)
        )
        if not owns_booking:
            return jsonify({"error": "You can only generate QR links for your own booking."}), 403

    base_url = current_app.config.get("APP_BASE_URL", "http://127.0.0.1:5000").rstrip("/")
    checkin_url = f"{base_url}/checkin/{booking.checkin_token}"
    qr_svg = generate_qr_svg(checkin_url)
    record_audit(
        actor=current_actor_label(),
        action="qr_link_generated",
        entity_type="booking",
        entity_id=booking.id,
        details={"pnr": booking.pnr},
        user_id=current_user.id,
    )
    db.session.commit()
    return jsonify({"pnr": booking.pnr, "checkin_url": checkin_url, "qr_svg": qr_svg}), 200


@api_bp.route("/audit", methods=["GET"])
@roles_required("operator", "admin")
def get_audit_logs():
    action_filter = (request.args.get("action") or "").strip()
    query = AuditLog.query
    if action_filter:
        query = query.filter(AuditLog.action == action_filter)
    logs = [a.to_dict() for a in query.order_by(AuditLog.id.desc()).limit(100).all()]
    return jsonify({"audit_logs": logs})


@api_bp.route("/audit/export.csv", methods=["GET"])
@roles_required("operator", "admin")
def export_audit_report():
    logs = AuditLog.query.order_by(AuditLog.id.desc()).all()
    csv_body = export_audit_csv(logs)
    record_audit(
        actor=current_actor_label(),
        action="audit_report_exported",
        entity_type="audit_log",
        entity_id="csv",
        details={"row_count": len(logs)},
        user_id=current_user.id,
    )
    db.session.commit()
    return Response(
        csv_body,
        mimetype="text/csv",
        headers={"Content-Disposition": "attachment; filename=aeronexus_audit_report.csv"},
    )


@api_bp.route("/admin/users/<int:user_id>", methods=["POST"])
@roles_required("admin")
def admin_update_user_api(user_id: int):
    payload = request.get_json(silent=True) or {}
    try:
        data = AdminUserUpdateInput.model_validate(payload)
    except ValidationError as exc:
        return _validation_error_response(exc)

    target = db.session.get(User, user_id)
    if target is None:
        return jsonify({"error": "User not found"}), 404
    target.role = data.role
    target.active_flag = data.is_active
    record_audit(
        actor=current_actor_label(),
        action="admin_updated_user",
        entity_type="user",
        entity_id=target.id,
        details={"role": data.role, "is_active": data.is_active},
        user_id=current_user.id,
    )
    db.session.commit()
    return jsonify({"user": target.to_dict()}), 200


@api_bp.route("/seed/reset", methods=["POST"])
@roles_required("operator", "admin")
def reset_seed():
    AssistanceRequest.query.delete()
    Notification.query.delete()
    RecoveryPlan.query.delete()
    Disruption.query.delete()
    db.session.commit()
    seed_database(current_app, force=True)
    _SHARED_CACHE.clear()
    record_audit(
        actor=current_actor_label(),
        action="demo_data_reset",
        entity_type="digital_twin",
        entity_id="HYD-BOM-VTZ",
        details={},
        user_id=current_user.id,
    )
    db.session.commit()
    return jsonify({"status": "reset_complete"}), 200
