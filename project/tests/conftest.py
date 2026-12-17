"""Shared pytest fixtures for AeroNexus."""

from __future__ import annotations

import re

import pytest

from aeronexus import create_app
from aeronexus.extensions import db
from aeronexus.routes.auth import login_rate_limiter
from aeronexus.seed import seed_database


@pytest.fixture()
def app():
    login_rate_limiter.clear_all()
    app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "AUTO_SEED": False,
            "GROQ_API_KEY": "",
            "TWILIO_MOCK_MODE": True,
        }
    )
    with app.app_context():
        seed_database(app, force=True)
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


def get_csrf_token(client) -> str:
    resp = client.get("/")
    match = re.search(r'<meta name="csrf-token" content="([^"]+)"', resp.data.decode("utf-8"))
    assert match is not None, "CSRF meta token missing from response"
    return match.group(1)
