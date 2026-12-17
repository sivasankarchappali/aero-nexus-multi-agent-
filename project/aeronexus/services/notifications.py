"""Twilio WhatsApp Sandbox notification service with automatic mock mode."""

from __future__ import annotations

import secrets
from typing import Any, Callable

from flask import current_app
from twilio.rest import Client as TwilioClient

from aeronexus.extensions import db
from aeronexus.models import Booking, Notification, RecoveryPlan, utc_now
from aeronexus.services.audit import record_audit


class WhatsAppNotifier:
    """Sends WhatsApp passenger notifications via Twilio Sandbox or mock mode."""

    def __init__(
        self,
        account_sid: str = "",
        auth_token: str = "",
        whatsapp_from: str = "whatsapp:+14155238886",
        mock_mode: bool = True,
        client_factory: Callable[[str, str], Any] | None = None,
    ) -> None:
        self.account_sid = account_sid.strip()
        self.auth_token = auth_token.strip()
        self.whatsapp_from = whatsapp_from.strip()
        self.mock_mode = mock_mode or not (self.account_sid and self.auth_token)
        self.client_factory = client_factory or (lambda sid, tok: TwilioClient(sid, tok))

    def send_message(self, to_whatsapp: str, body: str) -> tuple[str, str | None, str | None]:
        """Return (status, provider_sid, error_message)."""
        recipient = to_whatsapp if to_whatsapp.startswith("whatsapp:") else f"whatsapp:{to_whatsapp}"
        if self.mock_mode:
            return "mock_sent", f"SIM-WA-{secrets.token_hex(6).upper()}", None

        try:
            client = self.client_factory(self.account_sid, self.auth_token)
            msg = client.messages.create(
                from_=self.whatsapp_from,
                to=recipient,
                body=body,
            )
            return "sent", getattr(msg, "sid", None), None
        except Exception as exc:
            return "failed", None, str(exc)[:250]


def build_notifier_from_config(client_factory: Callable[[str, str], Any] | None = None) -> WhatsAppNotifier:
    cfg = current_app.config
    return WhatsAppNotifier(
        account_sid=cfg.get("TWILIO_ACCOUNT_SID", ""),
        auth_token=cfg.get("TWILIO_AUTH_TOKEN", ""),
        whatsapp_from=cfg.get("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886"),
        mock_mode=bool(cfg.get("TWILIO_MOCK_MODE", True)),
        client_factory=client_factory,
    )


def dispatch_plan_notifications(
    plan: RecoveryPlan,
    operator_username: str,
    notifier: WhatsAppNotifier | None = None,
    user_id: int | None = None,
) -> list[dict]:
    """Dispatch WhatsApp + QR check-in notifications for an approved recovery plan."""
    disruption = plan.disruption
    if disruption is None or disruption.flight is None:
        return []

    flight = disruption.flight
    base_url = current_app.config.get("APP_BASE_URL", "http://127.0.0.1:5000").rstrip("/")
    sender = notifier or build_notifier_from_config()

    bookings = (
        Booking.query.filter(
            Booking.flight_id == flight.id,
            Booking.booking_status != "cancelled",
        )
        .order_by(Booking.id.asc())
        .all()
    )

    dispatched: list[dict] = []
    for booking in bookings:
        pax = booking.passenger
        if pax is None:
            continue

        checkin_url = f"{base_url}/checkin/{booking.checkin_token}"
        active_flight = booking.rebooked_flight or flight
        gate_label = active_flight.gate.gate_code if active_flight.gate else "TBD"

        if booking.rebooked_flight is not None:
            status_line = (
                f"You have been rebooked onto {active_flight.flight_number} "
                f"({active_flight.origin_code}->{active_flight.destination_code}), Gate {gate_label}."
            )
        elif disruption.disruption_type == "delay":
            status_line = (
                f"Flight {flight.flight_number} is delayed by {disruption.delay_minutes}m. "
                f"Updated Gate: {gate_label}."
            )
        elif disruption.disruption_type == "diversion":
            status_line = (
                f"Flight {flight.flight_number} is diverted to {disruption.diversion_airport_code}. "
                f"Ground assistance is standing by."
            )
        else:
            status_line = (
                f"Flight {flight.flight_number} is cancelled. Please visit our transfer desk or check link below."
            )

        body = (
            f"[AeroNexus Alert] Hi {pax.full_name}, PNR {booking.pnr}: {status_line} "
            f"QR Check-In & Boarding Pass: {checkin_url}"
        )
        subject = f"AeroNexus Update: {flight.flight_number} ({booking.pnr})"

        status, sid, err = sender.send_message(pax.whatsapp_number, body)
        notif = Notification(
            disruption_id=disruption.id,
            recovery_plan_id=plan.id,
            passenger_id=pax.id,
            booking_id=booking.id,
            user_id=user_id if user_id is not None else plan.user_id,
            channel="whatsapp",
            recipient=pax.whatsapp_number,
            subject=subject,
            body=body,
            checkin_url=checkin_url,
            status=status,
            provider_sid=sid,
            error_message=err,
            sent_at=utc_now() if status in ("sent", "mock_sent") else None,
        )
        db.session.add(notif)
        db.session.flush()
        dispatched.append(notif.to_dict())

    record_audit(
        actor=operator_username,
        action="whatsapp_notifications_dispatched",
        entity_type="recovery_plan",
        entity_id=plan.id,
        details={
            "count": len(dispatched),
            "mock_mode": sender.mock_mode,
            "statuses": [d["status"] for d in dispatched],
        },
        user_id=user_id,
    )
    return dispatched
