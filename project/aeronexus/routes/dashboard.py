"""HTML Dashboard, QR check-in, and healthcheck routes."""

from __future__ import annotations

from flask import Blueprint, abort, current_app, jsonify, render_template
from flask_login import current_user, login_required

from aeronexus.routes.auth import current_actor_label
from aeronexus.services.checkin import confirm_digital_checkin, get_checkin_context

dashboard_bp = Blueprint("dashboard", __name__)


@dashboard_bp.route("/health", methods=["GET"])
def health():
    return jsonify({"status": "ok", "service": "AeroNexus"}), 200


@dashboard_bp.route("/", methods=["GET"])
def index():
    """Public guest-accessible homepage dashboard (read-only/demo for guests)."""
    return render_template("dashboard.html", current_user=current_user)


@dashboard_bp.route("/checkin/<token>", methods=["GET"])
@login_required
def checkin_page(token: str):
    base_url = current_app.config.get("APP_BASE_URL", "http://127.0.0.1:5000").rstrip("/")
    ctx = get_checkin_context(token, f"{base_url}/checkin/{token}")
    if ctx is None:
        abort(404)
    return render_template("checkin.html", **ctx)


@dashboard_bp.route("/checkin/<token>/confirm", methods=["POST"])
@login_required
def checkin_confirm(token: str):
    booking = confirm_digital_checkin(token, user_id=current_user.id)
    if booking is None:
        abort(404)
    base_url = current_app.config.get("APP_BASE_URL", "http://127.0.0.1:5000").rstrip("/")
    ctx = get_checkin_context(token, f"{base_url}/checkin/{token}")
    return render_template("checkin.html", **ctx, actor=current_actor_label())
