"""Tokenized QR check-in pass generation and confirmation service."""

from __future__ import annotations

import io
from typing import Any

import qrcode
import qrcode.image.svg

from aeronexus.extensions import db
from aeronexus.models import Booking
from aeronexus.services.audit import record_audit


def generate_qr_svg(payload_url: str) -> str:
    """Generate an inline SVG QR code without requiring Pillow/C imaging libs."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=2,
    )
    qr.add_data(payload_url)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    return buf.getvalue().decode("utf-8")


def get_checkin_context(token: str, full_url: str) -> dict[str, Any] | None:
    """Build passenger boarding pass context for a given check-in token."""
    booking = Booking.query.filter_by(checkin_token=token).first()
    if booking is None:
        return None

    active_flight = booking.rebooked_flight or booking.flight
    return {
        "booking": booking,
        "passenger": booking.passenger,
        "active_flight": active_flight,
        "original_flight": booking.flight,
        "gate": active_flight.gate if active_flight else None,
        "checkin_url": full_url,
        "qr_svg": generate_qr_svg(full_url),
    }


def confirm_digital_checkin(token: str, user_id: int | None = None) -> Booking | None:
    """Mark booking as checked_in via passenger QR check-in link."""
    booking = Booking.query.filter_by(checkin_token=token).first()
    if booking is None:
        return None
    if booking.booking_status != "checked_in":
        booking.booking_status = "checked_in"
        record_audit(
            actor=f"passenger:{booking.pnr}",
            action="passenger_qr_checkin",
            entity_type="booking",
            entity_id=booking.id,
            details={"pnr": booking.pnr},
            user_id=user_id,
        )
        db.session.commit()
    return booking
