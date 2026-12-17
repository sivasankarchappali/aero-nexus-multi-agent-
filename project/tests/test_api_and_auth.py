"""Phase 4 & Access-Model tests: Guest access, Auth, Roles, CSRF, Rate Limits, and Data Isolation."""

from __future__ import annotations

import re

from aeronexus.models import (
    AssistanceRequest,
    AuditLog,
    Booking,
    CrewMember,
    Disruption,
    Flight,
    Notification,
    RecoveryPlan,
    User,
)
from tests.conftest import get_csrf_token


def _login(client, identifier="ops_admin", password="AeroNexusOps!2026", remember=False, next_url=None):
    token = get_csrf_token(client)
    url = f"/login?next={next_url}" if next_url else "/login"
    payload = {"identifier": identifier, "password": password, "csrf_token": token}
    if remember:
        payload["remember"] = "1"
    return client.post(url, data=payload, follow_redirects=False)


def _headers(client):
    return {"X-CSRFToken": get_csrf_token(client)}


def test_guest_access_public_pages_and_stateless_demo(app, client):
    # Home page opens directly for guests without redirecting to /login
    home = client.get("/")
    assert home.status_code == 200
    assert b"AeroNexus" in home.data
    assert b"Guest Mode" in home.data

    # Public overview returns airports/flights/weather, hides sensitive user/audit data
    ov = client.get("/api/overview")
    assert ov.status_code == 200
    data = ov.get_json()
    assert data["viewer"]["role"] == "guest"
    assert {a["code"] for a in data["airports"]} == {"HYD", "BOM", "VTZ"}
    assert len(data["flights"]) >= 8
    assert data["bookings"] == []
    assert data["notifications"] == []
    assert data["audit_logs"] == []

    # Guest stateless demo simulator runs without saving or changing DB
    an101 = Flight.query.filter_by(flight_number="AN101").first()
    demo = client.post(
        "/api/disruptions/demo",
        json={
            "flight_id": an101.id,
            "disruption_type": "delay",
            "cause": "Monsoon holding",
            "delay_minutes": 90,
        },
        headers=_headers(client),
    )
    assert demo.status_code == 200
    demo_json = demo.get_json()
    assert demo_json["demo_mode"] is True
    assert demo_json["saved"] is False
    assert len(demo_json["plan"]["prioritized_actions"]) >= 1

    # Verify zero DB writes occurred in demo mode
    assert Disruption.query.count() == 0
    assert RecoveryPlan.query.count() == 0
    assert Notification.query.count() == 0
    assert Flight.query.filter_by(flight_number="AN101").first().status == "scheduled"


def test_guest_blocked_from_all_write_and_protected_endpoints(app, client):
    hdrs = _headers(client)
    assert client.post("/api/disruptions/simulate", json={}, headers=hdrs).status_code == 401
    assert client.post("/api/plans/1/approve", headers=hdrs).status_code == 401
    assert client.post("/api/plans/1/reject", json={"reason": "no"}, headers=hdrs).status_code == 401
    assert client.post("/api/rebook/manual", json={}, headers=hdrs).status_code == 401
    assert client.post("/api/requests", json={"request_type": "rebooking", "notes": "help"}, headers=hdrs).status_code == 401
    assert client.post("/api/bookings/1/qr", headers=hdrs).status_code == 401
    assert client.get("/api/audit").status_code == 401
    assert client.get("/api/audit/export.csv").status_code == 401
    assert client.post("/api/seed/reset", headers=hdrs).status_code == 401

    # Protected HTML pages redirect guests to /login?next=...
    prof = client.get("/profile", follow_redirects=False)
    assert prof.status_code == 302
    assert "/login" in prof.headers["Location"]


def test_csrf_enforced_and_login_rate_limited(app, client):
    # POST without CSRF token fails with 400
    no_csrf = client.post("/login", data={"identifier": "ops_admin", "password": "AeroNexusOps!2026"})
    assert no_csrf.status_code == 400

    # Rate limit after 5 failed attempts
    for _ in range(5):
        resp = _login(client, identifier="ops_admin", password="wrong")
        assert resp.status_code == 200
        assert b"Invalid operator credentials" in resp.data

    locked = _login(client, identifier="ops_admin", password="AeroNexusOps!2026")
    assert locked.status_code == 429
    assert b"Too many failed sign-in attempts" in locked.data


def test_signup_login_logout_redirect_and_password_reset(app, client):
    token = get_csrf_token(client)
    # Signup with redirect-back (?next=/?pending_action=rebook)
    resp = client.post(
        "/signup?next=/?pending_action=rebook",
        data={
            "name": "Priya Student",
            "email": "priya.student@example.com",
            "password": "StrongPass!2026",
            "phone_number": "+919811112222",
            "remember": "1",
            "csrf_token": token,
        },
        follow_redirects=False,
    )
    assert resp.status_code == 302
    assert "/?pending_action=rebook" in resp.headers["Location"]

    # Profile accessible when logged in
    prof = client.get("/profile")
    assert prof.status_code == 200
    assert b"Priya Student" in prof.data

    # Logout returns to public guest home page
    out = client.post("/logout", data={"csrf_token": get_csrf_token(client)}, follow_redirects=False)
    assert out.status_code == 302
    assert client.get("/profile", follow_redirects=False).status_code == 302

    # Mock email password reset flow
    forgot = client.post(
        "/forgot-password",
        data={"email": "priya.student@example.com", "csrf_token": get_csrf_token(client)},
    )
    assert forgot.status_code == 200
    match = re.search(r'href="(/reset-password/[^"]+)"', forgot.data.decode("utf-8"))
    assert match is not None
    reset_url = match.group(1)

    reset = client.post(
        reset_url,
        data={"password": "NewStrongPass!99", "csrf_token": get_csrf_token(client)},
        follow_redirects=False,
    )
    assert reset.status_code == 302

    # Login with new password & redirect-back to /my-requests
    ok = _login(
        client,
        identifier="priya.student@example.com",
        password="NewStrongPass!99",
        remember=True,
        next_url="/my-requests",
    )
    assert ok.status_code == 302
    assert ok.headers["Location"].endswith("/my-requests")


def test_role_permissions_and_user_data_isolation(app, client):
    # 1. Create two passenger users (User A and User B)
    hdrs = _headers(client)
    client.post(
        "/signup",
        data={
            "name": "User Alpha",
            "email": "alpha@example.com",
            "password": "Password!123",
            "csrf_token": get_csrf_token(client),
        },
    )
    req_a = client.post(
        "/api/requests",
        json={"request_type": "rebooking", "pnr": "SIMPNR01", "notes": "Alpha needs AN203"},
        headers=_headers(client),
    )
    assert req_a.status_code == 201

    # Passenger role blocked from operator/admin actions (403)
    an101 = Flight.query.filter_by(flight_number="AN101").first()
    assert (
        client.post(
            "/api/disruptions/simulate",
            json={"flight_id": an101.id, "disruption_type": "delay", "cause": "Fog", "delay_minutes": 60},
            headers=_headers(client),
        ).status_code
        == 403
    )
    assert client.get("/api/audit").status_code == 403
    assert client.get("/api/audit/export.csv").status_code == 403
    assert client.get("/admin/users", follow_redirects=False).status_code == 403

    client.post("/logout", data={"csrf_token": get_csrf_token(client)})

    # User B signs up and submits their own request
    client.post(
        "/signup",
        data={
            "name": "User Beta",
            "email": "beta@example.com",
            "password": "Password!123",
            "csrf_token": get_csrf_token(client),
        },
    )
    client.post(
        "/api/requests",
        json={"request_type": "special_assistance", "notes": "Beta wheelchair request"},
        headers=_headers(client),
    )

    # User B sees ONLY their own request, NEVER User A's request
    my_reqs = client.get("/api/requests").get_json()["requests"]
    assert len(my_reqs) == 1
    assert "Beta wheelchair request" in my_reqs[0]["notes"]

    my_page = client.get("/my-requests").data.decode("utf-8")
    assert "Beta wheelchair request" in my_page
    assert "Alpha needs AN203" not in my_page
    client.post("/logout", data={"csrf_token": get_csrf_token(client)})

    # 2. Operator can run/save/approve recovery plans, blocked from /admin/users
    _login(client, identifier="ops_admin", password="AeroNexusOps!2026")
    assert client.get("/admin/users", follow_redirects=False).status_code == 403

    sim = client.post(
        "/api/disruptions/simulate",
        json={"flight_id": an101.id, "disruption_type": "delay", "cause": "Monsoon", "delay_minutes": 90},
        headers=_headers(client),
    )
    assert sim.status_code == 201
    plan_id = sim.get_json()["plan"]["id"]
    assert Booking.query.filter_by(booking_status="rebooked").count() == 0

    app_resp = client.post(f"/api/plans/{plan_id}/approve", headers=_headers(client))
    assert app_resp.status_code == 200
    assert app_resp.get_json()["executed"]["passenger_rebookings"] == 3
    assert CrewMember.query.filter_by(employee_id="CRW-HYD-11").first().assigned_flight_id == an101.id

    # Operator sees all passenger requests
    all_reqs = client.get("/api/requests").get_json()["requests"]
    assert len(all_reqs) == 2
    client.post("/logout", data={"csrf_token": get_csrf_token(client)})

    # 3. Admin can manage users and view all audit logs
    _login(client, identifier="admin@aeronexus.local", password="AeroAdmin!2026")
    admin_page = client.get("/admin/users")
    assert admin_page.status_code == 200
    assert b"alpha@example.com" in admin_page.data

    alpha = User.query.filter_by(email="alpha@example.com").first()
    promote = client.post(
        f"/api/admin/users/{alpha.id}",
        json={"role": "operator", "is_active": True},
        headers=_headers(client),
    )
    assert promote.status_code == 200
    assert promote.get_json()["user"]["role"] == "operator"
    assert AuditLog.query.filter_by(action="admin_updated_user").count() >= 1
