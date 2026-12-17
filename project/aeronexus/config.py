"""AeroNexus configuration module."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _normalize_database_url(raw_url: str | None) -> str:
    if not raw_url:
        instance_dir = BASE_DIR / "instance"
        instance_dir.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{(instance_dir / 'aeronexus.db').as_posix()}"
    if raw_url.startswith("postgres://"):
        return raw_url.replace("postgres://", "postgresql://", 1)
    return raw_url


def _as_bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class AirportMetadata:
    code: str
    name: str
    city: str
    latitude: float
    longitude: float
    terminals: str


AIRPORTS_CONFIG: dict[str, AirportMetadata] = {
    "HYD": AirportMetadata(
        code="HYD",
        name="Rajiv Gandhi International Airport",
        city="Hyderabad",
        latitude=17.2403,
        longitude=78.4294,
        terminals="T1",
    ),
    "BOM": AirportMetadata(
        code="BOM",
        name="Chhatrapati Shivaji Maharaj International Airport",
        city="Mumbai",
        latitude=19.0896,
        longitude=72.8656,
        terminals="T1,T2",
    ),
    "VTZ": AirportMetadata(
        code="VTZ",
        name="Visakhapatnam International Airport",
        city="Visakhapatnam",
        latitude=17.7212,
        longitude=83.2245,
        terminals="T1",
    ),
}


@dataclass
class Config:
    SECRET_KEY: str = field(
        default_factory=lambda: os.getenv("SECRET_KEY", "aeronexus-dev-secret-change-in-prod")
    )
    SQLALCHEMY_DATABASE_URI: str = field(
        default_factory=lambda: _normalize_database_url(os.getenv("DATABASE_URL"))
    )
    SQLALCHEMY_TRACK_MODIFICATIONS: bool = False
    SQLALCHEMY_ENGINE_OPTIONS: dict = field(default_factory=lambda: {"pool_pre_ping": True})

    OPERATOR_DEFAULT_USERNAME: str = field(
        default_factory=lambda: os.getenv("OPERATOR_DEFAULT_USERNAME", "ops_admin")
    )
    OPERATOR_DEFAULT_PASSWORD: str = field(
        default_factory=lambda: os.getenv("OPERATOR_DEFAULT_PASSWORD", "AeroNexusOps!2026")
    )
    ADMIN_DEFAULT_EMAIL: str = field(
        default_factory=lambda: os.getenv("ADMIN_DEFAULT_EMAIL", "admin@aeronexus.local")
    )
    ADMIN_DEFAULT_PASSWORD: str = field(
        default_factory=lambda: os.getenv("ADMIN_DEFAULT_PASSWORD", "AeroAdmin!2026")
    )
    PASSENGER_DEFAULT_EMAIL: str = field(
        default_factory=lambda: os.getenv("PASSENGER_DEFAULT_EMAIL", "passenger@aeronexus.local")
    )
    PASSENGER_DEFAULT_PASSWORD: str = field(
        default_factory=lambda: os.getenv("PASSENGER_DEFAULT_PASSWORD", "AeroUser!2026")
    )

    SESSION_COOKIE_HTTPONLY: bool = True
    SESSION_COOKIE_SAMESITE: str = "Lax"
    SESSION_COOKIE_SECURE: bool = field(
        default_factory=lambda: _as_bool(os.getenv("SESSION_COOKIE_SECURE"), default=False)
    )
    REMEMBER_COOKIE_HTTPONLY: bool = True
    REMEMBER_COOKIE_SAMESITE: str = "Lax"
    REMEMBER_COOKIE_DURATION: timedelta = field(default_factory=lambda: timedelta(days=14))
    WTF_CSRF_ENABLED: bool = True
    LOGIN_MAX_ATTEMPTS: int = 5
    LOGIN_LOCKOUT_SECONDS: int = 300

    GROQ_API_KEY: str = field(default_factory=lambda: os.getenv("GROQ_API_KEY", ""))
    GROQ_PRIMARY_MODEL: str = field(
        default_factory=lambda: os.getenv("GROQ_PRIMARY_MODEL", "llama-3.3-70b-versatile")
    )
    GROQ_FALLBACK_MODEL: str = field(
        default_factory=lambda: os.getenv("GROQ_FALLBACK_MODEL", "llama-3.1-8b-instant")
    )
    GROQ_TIMEOUT_SECONDS: float = field(
        default_factory=lambda: float(os.getenv("GROQ_TIMEOUT_SECONDS", "15"))
    )

    API_TIMEOUT_SECONDS: float = field(
        default_factory=lambda: float(os.getenv("API_TIMEOUT_SECONDS", "2.5"))
    )
    API_CACHE_TTL_SECONDS: int = field(
        default_factory=lambda: int(os.getenv("API_CACHE_TTL_SECONDS", "120"))
    )
    OPENSKY_API_URL: str = field(
        default_factory=lambda: os.getenv(
            "OPENSKY_API_URL", "https://opensky-network.org/api/states/all"
        )
    )
    FLIGHT_SCHEDULE_API_URL: str = field(
        default_factory=lambda: os.getenv("FLIGHT_SCHEDULE_API_URL", "")
    )
    FLIGHT_SCHEDULE_API_KEY: str = field(
        default_factory=lambda: os.getenv("FLIGHT_SCHEDULE_API_KEY", "")
    )
    WEATHER_API_URL: str = field(
        default_factory=lambda: os.getenv(
            "WEATHER_API_URL", "https://api.open-meteo.com/v1/forecast"
        )
    )

    # Configurable FDTL Crew Duty Limits & Connection Cutoffs
    FDTL_MAX_DUTY_HOURS: float = field(
        default_factory=lambda: float(os.getenv("FDTL_MAX_DUTY_HOURS", "10.0"))
    )
    FDTL_MAX_FLIGHT_HOURS: float = field(
        default_factory=lambda: float(os.getenv("FDTL_MAX_FLIGHT_HOURS", "8.0"))
    )
    FDTL_MIN_REST_HOURS: float = field(
        default_factory=lambda: float(os.getenv("FDTL_MIN_REST_HOURS", "12.0"))
    )
    FDTL_WARNING_THRESHOLD_HOURS: float = field(
        default_factory=lambda: float(os.getenv("FDTL_WARNING_THRESHOLD_HOURS", "1.5"))
    )
    MIN_CONNECTION_MINUTES: int = field(
        default_factory=lambda: int(os.getenv("MIN_CONNECTION_MINUTES", "45"))
    )

    TWILIO_MOCK_MODE: bool = field(
        default_factory=lambda: _as_bool(os.getenv("TWILIO_MOCK_MODE"), default=True)
    )
    TWILIO_ACCOUNT_SID: str = field(default_factory=lambda: os.getenv("TWILIO_ACCOUNT_SID", ""))
    TWILIO_AUTH_TOKEN: str = field(default_factory=lambda: os.getenv("TWILIO_AUTH_TOKEN", ""))
    TWILIO_WHATSAPP_FROM: str = field(
        default_factory=lambda: os.getenv("TWILIO_WHATSAPP_FROM", "whatsapp:+14155238886")
    )

    APP_BASE_URL: str = field(
        default_factory=lambda: os.getenv("APP_BASE_URL", "http://127.0.0.1:5000").rstrip("/")
    )
    AUTO_SEED: bool = True
