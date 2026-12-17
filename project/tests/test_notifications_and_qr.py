"""Phase 5 tests: Twilio/mock WhatsApp notifications, QR check-in links, and audit CSV export."""

from __future__ import annotations

from types import SimpleNamespace

from aeronexus.models import Booking, Flight, Notification
from aeronexus.services.notifications import WhatsAppNotifier
from tests.conftest import get_csrf_token


def _login(client):
    token = get_csrf_token(client)
    return client.post(
        "/login",
        data={
            "identifier": "ops_admin",
            "password": "AeroNexusOps!2026",
            "csrf_token": token,
        },
        follow_redirects=False,
    )


def _headers(client):
    return {"X-CSRFToken": get_csrf_token(client)}


def test_whatsapp_mock_dispatch_on_approval_and_qr_checkin(app, client):
    _login(client)
    an101 = Flight.query.filter_by(flight_number="AN101").first()

    sim = client.post(
        "/api/disruptions/simulate",
        json={
            "flight_id": an101.id,
            "disruption_type": "delay",
            "cause": "Monsoon holding",
            "delay_minutes": 90,
        },
        headers=_headers(client),
    )
    assert sim.status_code == 201
    plan_id = sim.get_json()["plan"]["id"]

    # Approval gate: zero notifications before approval
    assert Notification.query.count() == 0

    app_resp = client.post(f"/api/plans/{plan_id}/approve", headers=_headers(client))
    assert app_resp.status_code == 200
    assert app_resp.get_json()["executed"]["notifications_dispatched"] == 5

    notifs = Notification.query.all()
    assert len(notifs) == 5
    assert all(n.status == "mock_sent" for n in notifs)
    assert all("/checkin/" in n.body for n in notifs)

    # Verify QR generation API and QR check-in page render + confirmation
    booking = Booking.query.filter_by(pnr="SIMPNR01").first()
    qr_api = client.post(f"/api/bookings/{booking.id}/qr", headers=_headers(client))
    assert qr_api.status_code == 200
    assert "<svg" in qr_api.get_json()["qr_svg"]

    qr_page = client.get(f"/checkin/{booking.checkin_token}")
    assert qr_page.status_code == 200
    assert b"<svg" in qr_page.data
    assert b"SIMPNR01" in qr_page.data
    assert b"AN203" in qr_page.data  # Rebooked flight shown!

    confirm = client.post(
        f"/checkin/{booking.checkin_token}/confirm",
        data={"csrf_token": get_csrf_token(client)},
    )
    assert confirm.status_code == 200
    assert b"CHECKED IN" in confirm.data

    # Invalid token returns 404
    assert client.get("/checkin/nonexistent-token").status_code == 404


def test_twilio_live_mode_and_error_resilience():
    sent_payloads = []

    class FakeMessages:
        def create(self, from_, to, body):
            sent_payloads.append({"from": from_, "to": to, "body": body})
            return SimpleNamespace(sid="SM1234567890")

    notifier = WhatsAppNotifier(
        account_sid="ACtest",
        auth_token="toktest",
        whatsapp_from="whatsapp:+14155238886",
        mock_mode=False,
        client_factory=lambda sid, tok: SimpleNamespace(messages=FakeMessages()),
    )
    status, sid, err = notifier.send_message("+919800000101", "Test alert")
    assert status == "sent"
    assert sid == "SM1234567890"
    assert err is None
    assert sent_payloads[0]["to"] == "whatsapp:+919800000101"

    class BrokenMessages:
        def create(self, from_, to, body):
            raise RuntimeError("Twilio 429 rate limit")

    broken = WhatsAppNotifier(
        account_sid="ACtest",
        auth_token="toktest",
        mock_mode=False,
        client_factory=lambda sid, tok: SimpleNamespace(messages=BrokenMessages()),
    )
    b_status, b_sid, b_err = broken.send_message("+919800000101", "Test alert")
    assert b_status == "failed"
    assert b_sid is None
    assert "429" in b_err


def test_audit_csv_export(app, client):
    _login(client)
    resp = client.get("/api/audit/export.csv")
    assert resp.status_code == 200
    assert "text/csv" in resp.content_type
    text = resp.data.decode("utf-8")
    assert "id,created_at,actor,action,entity_type,entity_id,details" in text
    assert "operator_login" in text
