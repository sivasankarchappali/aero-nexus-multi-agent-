"""AeroNexus Flask application factory."""

from __future__ import annotations

from flask import Flask, jsonify, redirect, request, url_for

from aeronexus.config import Config
from aeronexus.extensions import csrf, db, login_manager
from aeronexus.seed import seed_database


def create_app(config_override: dict | None = None) -> Flask:
    """Create and configure the AeroNexus Flask application."""
    app = Flask(__name__)
    cfg = Config()
    app.config.from_object(cfg)

    if config_override:
        app.config.update(config_override)

    db.init_app(app)
    csrf.init_app(app)
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"

    from aeronexus.models import User, ensure_schema_updates

    @login_manager.user_loader
    def load_user(user_id: str) -> User | None:
        try:
            return db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None

    @login_manager.unauthorized_handler
    def handle_unauthorized():
        if request.path.startswith("/api/"):
            return jsonify({"error": "Authentication required", "login_required": True}), 401
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))

    from aeronexus.routes.api import api_bp
    from aeronexus.routes.auth import auth_bp
    from aeronexus.routes.dashboard import dashboard_bp
    from aeronexus.services.notifications import dispatch_plan_notifications

    app.extensions["notification_dispatcher"] = dispatch_plan_notifications
    app.register_blueprint(auth_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(api_bp)

    with app.app_context():
        import aeronexus.models  # noqa: F401

        db.create_all()
        ensure_schema_updates(db.engine)
        if app.config.get("AUTO_SEED", True):
            seed_database(app)

    return app
