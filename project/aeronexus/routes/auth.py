"""Authentication, signup, password reset, role checks, and rate limiting."""

from __future__ import annotations

import secrets
import threading
import time
from datetime import timedelta
from functools import wraps
from urllib.parse import urlparse

from flask import (
    Blueprint,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required, login_user, logout_user
from pydantic import BaseModel, Field, ValidationError, field_validator

from aeronexus.extensions import db
from aeronexus.models import AssistanceRequest, AuditLog, Notification, User, utc_now
from aeronexus.services.audit import record_audit

auth_bp = Blueprint("auth", __name__)


class _LoginRateLimiter:
    """Thread-safe sliding-window login rate limiter."""

    def __init__(self) -> None:
        self._attempts: dict[str, list[float]] = {}
        self._lock = threading.Lock()

    def is_limited(self, key: str, max_attempts: int, window_seconds: int) -> bool:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            recent = [t for t in self._attempts.get(key, []) if t > cutoff]
            self._attempts[key] = recent
            return len(recent) >= max_attempts

    def record_failure(self, key: str, window_seconds: int) -> None:
        now = time.monotonic()
        cutoff = now - window_seconds
        with self._lock:
            recent = [t for t in self._attempts.get(key, []) if t > cutoff]
            recent.append(now)
            self._attempts[key] = recent

    def reset(self, key: str) -> None:
        with self._lock:
            self._attempts.pop(key, None)

    def clear_all(self) -> None:
        with self._lock:
            self._attempts.clear()


login_rate_limiter = _LoginRateLimiter()


class SignupInput(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(..., min_length=5, max_length=120)
    password: str = Field(..., min_length=8, max_length=128)
    phone_number: str | None = Field(default=None, max_length=32)

    @field_validator("email")
    @classmethod
    def validate_email(cls, v: str) -> str:
        cleaned = v.strip().lower()
        if "@" not in cleaned or "." not in cleaned.split("@")[-1]:
            raise ValueError("Please enter a valid email address.")
        return cleaned

    @field_validator("phone_number")
    @classmethod
    def validate_phone(cls, v: str | None) -> str | None:
        if v is None or not v.strip():
            return None
        cleaned = v.strip()
        if len(cleaned) < 7:
            raise ValueError("Phone number looks too short.")
        return cleaned


class ProfileUpdateInput(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    phone_number: str | None = Field(default=None, max_length=32)


class PasswordResetInput(BaseModel):
    password: str = Field(..., min_length=8, max_length=128)


def _is_safe_redirect(target: str | None) -> bool:
    if not target:
        return False
    parsed = urlparse(target)
    return parsed.scheme == "" and parsed.netloc == "" and target.startswith("/")


def _safe_next_url(raw_next: str | None) -> str:
    if _is_safe_redirect(raw_next):
        return raw_next  # type: ignore[return-value]
    return url_for("dashboard.index")


def roles_required(*allowed_roles: str):
    """Enforce authenticated user role on HTML or API routes."""

    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if current_user.role not in allowed_roles:
                if request.path.startswith("/api/"):
                    return (
                        jsonify(
                            {
                                "error": "You do not have permission for this action.",
                                "required_roles": list(allowed_roles),
                                "current_role": current_user.role,
                            }
                        ),
                        403,
                    )
                flash("You do not have permission to view that page.", "error")
                return redirect(url_for("dashboard.index")), 403
            return view(*args, **kwargs)

        return wrapped

    return decorator


def current_actor_label() -> str:
    if current_user.is_authenticated:
        return current_user.username or current_user.email
    return "guest"


@auth_bp.route("/signup", methods=["GET", "POST"])
def signup():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))

    next_url = request.args.get("next") or request.form.get("next")
    error = None

    if request.method == "POST":
        raw = {
            "name": (request.form.get("name") or "").strip(),
            "email": (request.form.get("email") or "").strip(),
            "password": request.form.get("password") or "",
            "phone_number": request.form.get("phone_number") or None,
        }
        try:
            data = SignupInput.model_validate(raw)
            if User.query.filter_by(email=data.email).first() is not None:
                error = "An account with that email already exists. Please sign in instead."
            else:
                user = User(
                    name=data.name,
                    email=data.email,
                    phone_number=data.phone_number,
                    role="user",
                )
                user.set_password(data.password)
                db.session.add(user)
                db.session.flush()
                record_audit(
                    actor=user.email,
                    action="user_signup",
                    entity_type="user",
                    entity_id=user.id,
                    details={"role": user.role},
                    user_id=user.id,
                )
                db.session.commit()
                login_user(user, remember=bool(request.form.get("remember")))
                return redirect(_safe_next_url(next_url))
        except ValidationError as exc:
            error = exc.errors()[0]["msg"]

    return render_template("signup.html", error=error, next_url=next_url or "")


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.index"))

    next_url = request.args.get("next") or request.form.get("next")
    error = None

    if request.method == "POST":
        identifier = (
            request.form.get("identifier") or request.form.get("username") or ""
        ).strip()
        password = request.form.get("password") or ""
        remember = bool(request.form.get("remember"))

        rate_key = f"{request.remote_addr or 'local'}:{identifier.lower()}"
        max_attempts = int(current_app.config.get("LOGIN_MAX_ATTEMPTS", 5))
        window_secs = int(current_app.config.get("LOGIN_LOCKOUT_SECONDS", 300))

        if login_rate_limiter.is_limited(rate_key, max_attempts, window_secs):
            error = "Too many failed sign-in attempts. Please wait a few minutes and try again."
            return render_template("login.html", error=error, next_url=next_url or ""), 429

        ident_lower = identifier.lower()
        user = User.query.filter(
            (User.email == ident_lower) | (User.username == identifier)
        ).first()

        if user and user.is_active and user.check_password(password):
            login_rate_limiter.reset(rate_key)
            login_user(user, remember=remember)
            record_audit(
                actor=user.username or user.email,
                action="operator_login",
                entity_type="user",
                entity_id=user.id,
                details={"role": user.role, "remote_addr": request.remote_addr},
                user_id=user.id,
            )
            db.session.commit()
            return redirect(_safe_next_url(next_url))

        login_rate_limiter.record_failure(rate_key, window_secs)
        error = "Invalid operator credentials." if identifier == "ops_admin" else "Invalid email/username or password."

    return render_template("login.html", error=error, next_url=next_url or "")


@auth_bp.route("/logout", methods=["POST"])
@login_required
def logout():
    actor = current_actor_label()
    uid = current_user.id
    record_audit(
        actor=actor,
        action="operator_logout",
        entity_type="user",
        entity_id=uid,
        details={},
        user_id=uid,
    )
    db.session.commit()
    logout_user()
    return redirect(url_for("dashboard.index"))


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    message = None
    mock_reset_url = None
    if request.method == "POST":
        email = (request.form.get("email") or "").strip().lower()
        user = User.query.filter_by(email=email).first()
        if user is not None:
            token = secrets.token_urlsafe(24)
            user.reset_token = token
            user.reset_token_expires_at = utc_now() + timedelta(minutes=30)
            record_audit(
                actor=user.email,
                action="password_reset_requested",
                entity_type="user",
                entity_id=user.id,
                details={"mock_email": True},
                user_id=user.id,
            )
            db.session.commit()
            mock_reset_url = url_for("auth.reset_password", token=token, _external=False)
        message = (
            "If an account matches that email, a password reset link has been prepared."
        )

    return render_template(
        "forgot_password.html", message=message, mock_reset_url=mock_reset_url
    )


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token: str):
    user = User.query.filter_by(reset_token=token).first()
    if (
        user is None
        or user.reset_token_expires_at is None
        or user.reset_token_expires_at < utc_now()
    ):
        return (
            render_template(
                "reset_password.html",
                token=token,
                error="This password reset link is invalid or has expired.",
                token_valid=False,
            ),
            400,
        )

    error = None
    if request.method == "POST":
        try:
            data = PasswordResetInput.model_validate(
                {"password": request.form.get("password") or ""}
            )
            user.set_password(data.password)
            user.reset_token = None
            user.reset_token_expires_at = None
            record_audit(
                actor=user.email,
                action="password_reset_completed",
                entity_type="user",
                entity_id=user.id,
                details={},
                user_id=user.id,
            )
            db.session.commit()
            flash("Your password has been updated. Please sign in.", "success")
            return redirect(url_for("auth.login"))
        except ValidationError as exc:
            error = exc.errors()[0]["msg"]

    return render_template(
        "reset_password.html", token=token, error=error, token_valid=True
    )


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    error = None
    success = None
    if request.method == "POST":
        try:
            data = ProfileUpdateInput.model_validate(
                {
                    "name": (request.form.get("name") or "").strip(),
                    "phone_number": request.form.get("phone_number") or None,
                }
            )
            current_user.name = data.name
            current_user.phone_number = data.phone_number
            record_audit(
                actor=current_actor_label(),
                action="profile_updated",
                entity_type="user",
                entity_id=current_user.id,
                details={"name": data.name},
                user_id=current_user.id,
            )
            db.session.commit()
            success = "Your profile and alert contact settings were saved."
        except ValidationError as exc:
            error = exc.errors()[0]["msg"]

    return render_template("profile.html", error=error, success=success)


@auth_bp.route("/my-requests", methods=["GET"])
@login_required
def my_requests():
    requests_list = (
        AssistanceRequest.query.filter_by(user_id=current_user.id)
        .order_by(AssistanceRequest.created_at.desc())
        .all()
    )
    notifications = (
        Notification.query.filter(
            (Notification.user_id == current_user.id)
            | (
                Notification.recipient == f"whatsapp:{current_user.phone_number}"
                if current_user.phone_number
                else False
            )
        )
        .order_by(Notification.created_at.desc())
        .limit(30)
        .all()
    )
    return render_template(
        "my_requests.html",
        requests_list=requests_list,
        notifications=notifications,
    )


@auth_bp.route("/admin/users", methods=["GET", "POST"])
@roles_required("admin")
def admin_users():
    message = None
    error = None
    if request.method == "POST":
        target_id = request.form.get("user_id", type=int)
        new_role = (request.form.get("role") or "").strip()
        active_val = request.form.get("is_active") == "true"
        target_user = db.session.get(User, target_id) if target_id else None
        if target_user is None or new_role not in {"user", "operator", "admin"}:
            error = "Invalid user or role selection."
        else:
            target_user.role = new_role
            target_user.active_flag = active_val
            record_audit(
                actor=current_actor_label(),
                action="admin_updated_user",
                entity_type="user",
                entity_id=target_user.id,
                details={"target_email": target_user.email, "role": new_role, "active": active_val},
                user_id=current_user.id,
            )
            db.session.commit()
            message = f"Updated {target_user.email} to role '{new_role}'."

    users = User.query.order_by(User.id.asc()).all()
    recent_audits = AuditLog.query.order_by(AuditLog.id.desc()).limit(50).all()
    return render_template(
        "admin_users.html",
        users=users,
        recent_audits=recent_audits,
        message=message,
        error=error,
    )
