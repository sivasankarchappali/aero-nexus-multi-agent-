"""Phase 1 tests: Digital-twin SQLAlchemy models, seed integrity, and PostgreSQL URL handling."""

from __future__ import annotations

from aeronexus.config import _normalize_database_url
from aeronexus.models import (
    Airport,
    AuditLog,
    Baggage,
    Booking,
    CrewMember,
    Disruption,
    Flight,
    Gate,
    Notification,
    Operator,
    Passenger,
    RecoveryPlan,
)


def test_postgres_url_normalization():
    assert (
        _normalize_database_url("postgres://user:pass@host:5432/db")
        == "postgresql://user:pass@host:5432/db"
    )
    assert (
        _normalize_database_url("postgresql://user:pass@host:5432/db")
        == "postgresql://user:pass@host:5432/db"
    )


def test_seed_airports_and_models_populated(app):
    airports = {a.code for a in Airport.query.all()}
    assert airports == {"HYD", "BOM", "VTZ"}
    assert all(a.is_simulated for a in Airport.query.all())

    assert Operator.query.count() >= 1
    assert Gate.query.count() >= 10
    assert Flight.query.count() >= 8
    assert Passenger.query.count() >= 8
    assert Booking.query.count() >= 8
    assert Baggage.query.count() >= 6
    assert CrewMember.query.count() >= 10
    assert AuditLog.query.count() >= 1

    # Verify all seeded digital twin records are explicitly marked simulated
    assert all(f.is_simulated for f in Flight.query.all())
    assert all(p.is_simulated for p in Passenger.query.all())
    assert all(b.is_simulated for b in Booking.query.all())
    assert all(bag.is_simulated for bag in Baggage.query.all())
    assert all(c.is_simulated for c in CrewMember.query.all())


def test_seed_relationships_and_rotation(app):
    an101 = Flight.query.filter_by(flight_number="AN101").first()
    an102 = Flight.query.filter_by(flight_number="AN102").first()
    assert an101 is not None and an102 is not None
    assert an102.previous_flight_id == an101.id

    connecting = Booking.query.filter(Booking.connecting_flight_id.isnot(None)).all()
    assert len(connecting) >= 3

    # Verify unused operational tables are queryable and empty before simulations
    assert Disruption.query.count() == 0
    assert RecoveryPlan.query.count() == 0
    assert Notification.query.count() == 0
