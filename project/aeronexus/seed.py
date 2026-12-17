"""Realistic simulated digital-twin seed data for HYD, BOM, and VTZ."""

from __future__ import annotations

import secrets
from datetime import timedelta

from flask import Flask

from aeronexus.config import AIRPORTS_CONFIG
from aeronexus.extensions import db
from aeronexus.models import (
    Airport,
    AssistanceRequest,
    AuditLog,
    Baggage,
    Booking,
    CrewMember,
    Flight,
    Gate,
    Operator,
    Passenger,
    User,
    utc_now,
)


def seed_default_users(app: Flask) -> None:
    """Ensure demo User accounts (operator, admin, passenger) exist without wiping users."""
    default_user = app.config.get("OPERATOR_DEFAULT_USERNAME", "ops_admin")
    default_pass = app.config.get("OPERATOR_DEFAULT_PASSWORD", "AeroNexusOps!2026")
    if User.query.filter_by(username=default_user).first() is None:
        op_user = User(
            name="Duty Operations Controller",
            email="operator@aeronexus.local",
            username=default_user,
            phone_number="+919800000001",
            role="operator",
        )
        op_user.set_password(default_pass)
        db.session.add(op_user)

    admin_email = app.config.get("ADMIN_DEFAULT_EMAIL", "admin@aeronexus.local")
    admin_pass = app.config.get("ADMIN_DEFAULT_PASSWORD", "AeroAdmin!2026")
    if User.query.filter_by(email=admin_email).first() is None:
        admin_user = User(
            name="AeroNexus System Admin",
            email=admin_email,
            username="admin",
            phone_number="+919800000002",
            role="admin",
        )
        admin_user.set_password(admin_pass)
        db.session.add(admin_user)

    pax_email = app.config.get("PASSENGER_DEFAULT_EMAIL", "passenger@aeronexus.local")
    pax_pass = app.config.get("PASSENGER_DEFAULT_PASSWORD", "AeroUser!2026")
    if User.query.filter_by(email=pax_email).first() is None:
        pax_user = User(
            name="Aarav Sharma (Passenger)",
            email=pax_email,
            username="passenger_demo",
            phone_number="+919800000101",
            role="user",
        )
        pax_user.set_password(pax_pass)
        db.session.add(pax_user)
    db.session.commit()


def seed_database(app: Flask, force: bool = False) -> bool:
    """Populate the database with simulated digital-twin data if empty.

    Returns True if seeding was performed, False if data already existed.
    """
    if not force and Airport.query.first() is not None:
        seed_default_users(app)
        return False

    if force:
        for model in (
            AssistanceRequest,
            AuditLog,
            Baggage,
            Booking,
            CrewMember,
            Flight,
            Gate,
            Passenger,
            Airport,
        ):
            db.session.query(model).delete()
        db.session.commit()

    # 1. Airports
    for meta in AIRPORTS_CONFIG.values():
        db.session.add(
            Airport(
                code=meta.code,
                name=meta.name,
                city=meta.city,
                latitude=meta.latitude,
                longitude=meta.longitude,
                terminals=meta.terminals,
                is_simulated=True,
            )
        )

    # 2. Default Operator & Users (preserve existing accounts across resets)
    default_user = app.config.get("OPERATOR_DEFAULT_USERNAME", "ops_admin")
    default_pass = app.config.get("OPERATOR_DEFAULT_PASSWORD", "AeroNexusOps!2026")
    if Operator.query.filter_by(username=default_user).first() is None:
        operator = Operator(
            username=default_user,
            full_name="AeroNexus Duty Controller (Simulated)",
            role="senior_ops_controller",
        )
        operator.set_password(default_pass)
        db.session.add(operator)
    seed_default_users(app)

    # 3. Gates across HYD, BOM, VTZ
    gates_spec = [
        ("HYD", "A1", "T1", "narrowbody", "occupied"),
        ("HYD", "A2", "T1", "narrowbody", "available"),
        ("HYD", "A3", "T1", "narrowbody", "available"),
        ("HYD", "B1", "T1", "widebody", "occupied"),
        ("HYD", "B2", "T1", "widebody", "available"),
        ("BOM", "G1", "T2", "narrowbody", "occupied"),
        ("BOM", "G2", "T2", "narrowbody", "occupied"),
        ("BOM", "G3", "T2", "narrowbody", "available"),
        ("BOM", "G4", "T2", "narrowbody", "available"),
        ("BOM", "W1", "T2", "widebody", "available"),
        ("VTZ", "V1", "T1", "narrowbody", "occupied"),
        ("VTZ", "V2", "T1", "narrowbody", "available"),
        ("VTZ", "V3", "T1", "narrowbody", "available"),
    ]
    gate_map: dict[tuple[str, str], Gate] = {}
    for airport_code, gate_code, terminal, size_cat, status in gates_spec:
        gate = Gate(
            airport_code=airport_code,
            gate_code=gate_code,
            terminal=terminal,
            size_category=size_cat,
            status=status,
            is_simulated=True,
        )
        db.session.add(gate)
        gate_map[(airport_code, gate_code)] = gate
    db.session.flush()

    # 4. Flights (anchored cleanly around current UTC hour)
    base = utc_now().replace(minute=0, second=0, microsecond=0)

    an101 = Flight(
        flight_number="AN101",
        airline="AeroNexus Air [SIMULATED]",
        origin_code="HYD",
        destination_code="BOM",
        aircraft_type="A320neo",
        aircraft_size="narrowbody",
        aircraft_reg="VT-AN1",
        icao24="800a01",
        scheduled_dep=base + timedelta(hours=1),
        scheduled_arr=base + timedelta(hours=2, minutes=25),
        estimated_dep=base + timedelta(hours=1),
        estimated_arr=base + timedelta(hours=2, minutes=25),
        status="scheduled",
        delay_minutes=0,
        gate_id=gate_map[("HYD", "A1")].id,
        seat_capacity=180,
        seats_booked=152,
        is_simulated=True,
    )
    db.session.add(an101)
    db.session.flush()

    an102 = Flight(
        flight_number="AN102",
        airline="AeroNexus Air [SIMULATED]",
        origin_code="BOM",
        destination_code="HYD",
        aircraft_type="A320neo",
        aircraft_size="narrowbody",
        aircraft_reg="VT-AN1",
        icao24="800a01",
        scheduled_dep=base + timedelta(hours=3, minutes=15),
        scheduled_arr=base + timedelta(hours=4, minutes=40),
        estimated_dep=base + timedelta(hours=3, minutes=15),
        estimated_arr=base + timedelta(hours=4, minutes=40),
        status="scheduled",
        delay_minutes=0,
        gate_id=gate_map[("BOM", "G1")].id,
        previous_flight_id=an101.id,
        seat_capacity=180,
        seats_booked=144,
        is_simulated=True,
    )

    an201 = Flight(
        flight_number="AN201",
        airline="AeroNexus Air [SIMULATED]",
        origin_code="BOM",
        destination_code="VTZ",
        aircraft_type="A320neo",
        aircraft_size="narrowbody",
        aircraft_reg="VT-AN2",
        icao24="800a02",
        scheduled_dep=base + timedelta(hours=3, minutes=10),
        scheduled_arr=base + timedelta(hours=5, minutes=5),
        estimated_dep=base + timedelta(hours=3, minutes=10),
        estimated_arr=base + timedelta(hours=5, minutes=5),
        status="scheduled",
        delay_minutes=0,
        gate_id=gate_map[("BOM", "G2")].id,
        seat_capacity=180,
        seats_booked=128,
        is_simulated=True,
    )

    an203 = Flight(
        flight_number="AN203",
        airline="AeroNexus Air [SIMULATED]",
        origin_code="BOM",
        destination_code="VTZ",
        aircraft_type="A320neo",
        aircraft_size="narrowbody",
        aircraft_reg="VT-AN3",
        icao24="800a03",
        scheduled_dep=base + timedelta(hours=5, minutes=30),
        scheduled_arr=base + timedelta(hours=7, minutes=25),
        estimated_dep=base + timedelta(hours=5, minutes=30),
        estimated_arr=base + timedelta(hours=7, minutes=25),
        status="scheduled",
        delay_minutes=0,
        gate_id=gate_map[("BOM", "G3")].id,
        seat_capacity=180,
        seats_booked=110,
        is_simulated=True,
    )

    an301 = Flight(
        flight_number="AN301",
        airline="AeroNexus Air [SIMULATED]",
        origin_code="VTZ",
        destination_code="HYD",
        aircraft_type="A320neo",
        aircraft_size="narrowbody",
        aircraft_reg="VT-AN4",
        icao24="800a04",
        scheduled_dep=base + timedelta(hours=2),
        scheduled_arr=base + timedelta(hours=3, minutes=15),
        estimated_dep=base + timedelta(hours=2),
        estimated_arr=base + timedelta(hours=3, minutes=15),
        status="scheduled",
        delay_minutes=0,
        gate_id=gate_map[("VTZ", "V1")].id,
        seat_capacity=180,
        seats_booked=135,
        is_simulated=True,
    )

    an302 = Flight(
        flight_number="AN302",
        airline="AeroNexus Air [SIMULATED]",
        origin_code="HYD",
        destination_code="VTZ",
        aircraft_type="A320neo",
        aircraft_size="narrowbody",
        aircraft_reg="VT-AN4",
        icao24="800a04",
        scheduled_dep=base + timedelta(hours=4, minutes=30),
        scheduled_arr=base + timedelta(hours=5, minutes=45),
        estimated_dep=base + timedelta(hours=4, minutes=30),
        estimated_arr=base + timedelta(hours=5, minutes=45),
        status="scheduled",
        delay_minutes=0,
        gate_id=gate_map[("HYD", "A2")].id,
        seat_capacity=180,
        seats_booked=95,
        is_simulated=True,
    )

    an401 = Flight(
        flight_number="AN401",
        airline="AeroNexus Air [SIMULATED]",
        origin_code="HYD",
        destination_code="BOM",
        aircraft_type="A321neo",
        aircraft_size="widebody",
        aircraft_reg="VT-AN5",
        icao24="800a05",
        scheduled_dep=base + timedelta(hours=3, minutes=45),
        scheduled_arr=base + timedelta(hours=5, minutes=10),
        estimated_dep=base + timedelta(hours=3, minutes=45),
        estimated_arr=base + timedelta(hours=5, minutes=10),
        status="scheduled",
        delay_minutes=0,
        gate_id=gate_map[("HYD", "B1")].id,
        seat_capacity=220,
        seats_booked=150,
        is_simulated=True,
    )

    an501 = Flight(
        flight_number="AN501",
        airline="AeroNexus Air [SIMULATED]",
        origin_code="BOM",
        destination_code="HYD",
        aircraft_type="A320neo",
        aircraft_size="narrowbody",
        aircraft_reg="VT-AN6",
        icao24="800a06",
        scheduled_dep=base + timedelta(hours=5, minutes=0),
        scheduled_arr=base + timedelta(hours=6, minutes=25),
        estimated_dep=base + timedelta(hours=5, minutes=0),
        estimated_arr=base + timedelta(hours=6, minutes=25),
        status="scheduled",
        delay_minutes=0,
        gate_id=gate_map[("BOM", "G1")].id,
        seat_capacity=180,
        seats_booked=102,
        is_simulated=True,
    )

    an601 = Flight(
        flight_number="AN601",
        airline="AeroNexus Air [SIMULATED]",
        origin_code="VTZ",
        destination_code="BOM",
        aircraft_type="A320neo",
        aircraft_size="narrowbody",
        aircraft_reg="VT-AN7",
        icao24="800a07",
        scheduled_dep=base + timedelta(hours=4),
        scheduled_arr=base + timedelta(hours=6),
        estimated_dep=base + timedelta(hours=4),
        estimated_arr=base + timedelta(hours=6),
        status="scheduled",
        delay_minutes=0,
        gate_id=gate_map[("VTZ", "V2")].id,
        seat_capacity=180,
        seats_booked=105,
        is_simulated=True,
    )

    # Extra flight occupying HYD A1 2h later to trigger gate conflict on HYD delay
    an701 = Flight(
        flight_number="AN701",
        airline="AeroNexus Air [SIMULATED]",
        origin_code="HYD",
        destination_code="VTZ",
        aircraft_type="A320neo",
        aircraft_size="narrowbody",
        aircraft_reg="VT-AN8",
        icao24="800a08",
        scheduled_dep=base + timedelta(hours=2, minutes=15),
        scheduled_arr=base + timedelta(hours=3, minutes=30),
        estimated_dep=base + timedelta(hours=2, minutes=15),
        estimated_arr=base + timedelta(hours=3, minutes=30),
        status="scheduled",
        delay_minutes=0,
        gate_id=gate_map[("HYD", "A1")].id,
        seat_capacity=180,
        seats_booked=120,
        is_simulated=True,
    )

    flights = [an101, an102, an201, an203, an301, an302, an401, an501, an601, an701]
    for f in flights[1:]:
        db.session.add(f)
    db.session.flush()

    # 5. Passengers
    passengers_spec = [
        ("Aarav Sharma", "aarav.sharma@sim.aeronexus.local", "whatsapp:+919800000101", "platinum", False),
        ("Priya Reddy", "priya.reddy@sim.aeronexus.local", "whatsapp:+919800000102", "gold", False),
        ("Rohan Verma", "rohan.verma@sim.aeronexus.local", "whatsapp:+919800000103", "standard", True),
        ("Meera Nair", "meera.nair@sim.aeronexus.local", "whatsapp:+919800000104", "silver", False),
        ("Vikram Rao", "vikram.rao@sim.aeronexus.local", "whatsapp:+919800000105", "gold", False),
        ("Ananya Iyer", "ananya.iyer@sim.aeronexus.local", "whatsapp:+919800000106", "standard", False),
        ("Karthikeya Das", "karthik.das@sim.aeronexus.local", "whatsapp:+919800000107", "platinum", False),
        ("Sneha Kulkarni", "sneha.kulkarni@sim.aeronexus.local", "whatsapp:+919800000108", "standard", False),
        ("Devendra Joshi", "dev.joshi@sim.aeronexus.local", "whatsapp:+919800000109", "silver", False),
        ("Niharika Patnaik", "niharika.p@sim.aeronexus.local", "whatsapp:+919800000110", "gold", False),
    ]
    passengers: list[Passenger] = []
    for name, email, phone, tier, assist in passengers_spec:
        pax = Passenger(
            full_name=f"{name} [SIM]",
            email=email,
            whatsapp_number=phone,
            loyalty_tier=tier,
            special_assistance=assist,
            is_simulated=True,
        )
        db.session.add(pax)
        passengers.append(pax)
    db.session.flush()

    # 6. Bookings (including connecting itineraries AN101 -> AN201)
    bookings_spec = [
        ("SIMPNR01", passengers[0], an101, an201, "12A", "Business"),
        ("SIMPNR02", passengers[1], an101, an201, "14C", "Economy"),
        ("SIMPNR03", passengers[2], an101, an201, "04F", "Economy"),
        ("SIMPNR04", passengers[3], an101, None, "18B", "Economy"),
        ("SIMPNR05", passengers[4], an101, None, "02A", "Business"),
        ("SIMPNR06", passengers[5], an102, None, "11D", "Economy"),
        ("SIMPNR07", passengers[6], an301, an401, "01A", "Business"),
        ("SIMPNR08", passengers[7], an301, None, "16E", "Economy"),
        ("SIMPNR09", passengers[8], an401, None, "22C", "Economy"),
        ("SIMPNR10", passengers[9], an601, None, "09B", "Economy"),
    ]
    bookings: list[Booking] = []
    for pnr, pax, flt, conn, seat, cabin in bookings_spec:
        booking = Booking(
            pnr=pnr,
            passenger_id=pax.id,
            flight_id=flt.id,
            connecting_flight_id=conn.id if conn else None,
            seat_number=seat,
            cabin_class=cabin,
            booking_status="confirmed",
            checkin_token=f"sim-{pnr.lower()}-{secrets.token_hex(4)}",
            is_simulated=True,
        )
        db.session.add(booking)
        bookings.append(booking)
    db.session.flush()

    # 7. Baggage
    bags_spec = [
        ("SIMBAG1001", bookings[0], passengers[0], an101, an201, 21.0, "checked", "HYD"),
        ("SIMBAG1002", bookings[1], passengers[1], an101, an201, 17.5, "checked", "HYD"),
        ("SIMBAG1003", bookings[2], passengers[2], an101, an201, 15.0, "checked", "HYD"),
        ("SIMBAG1004", bookings[3], passengers[3], an101, None, 19.2, "checked", "HYD"),
        ("SIMBAG1005", bookings[5], passengers[5], an102, None, 20.0, "checked", "BOM"),
        ("SIMBAG1006", bookings[6], passengers[6], an301, an401, 23.4, "checked", "VTZ"),
        ("SIMBAG1007", bookings[7], passengers[7], an301, None, 14.0, "checked", "VTZ"),
        ("SIMBAG1008", bookings[9], passengers[9], an601, None, 16.8, "checked", "VTZ"),
    ]
    for tag, bkg, pax, curr_f, tgt_f, wt, status, loc in bags_spec:
        db.session.add(
            Baggage(
                tag_number=tag,
                booking_id=bkg.id,
                passenger_id=pax.id,
                current_flight_id=curr_f.id,
                target_flight_id=tgt_f.id if tgt_f else None,
                weight_kg=wt,
                status=status,
                location_airport_code=loc,
                is_simulated=True,
            )
        )

    # 8. Crew Members (on-duty + rested standby at HYD, BOM, VTZ)
    crew_spec = [
        # On AN101 (Captain near 10h FDTL limit!)
        ("CRW-HYD-01", "Capt. Arjun Menon [SIM]", "captain", "HYD", an101.id, 8.8, 6.4, 14.0, "on_duty"),
        ("CRW-HYD-02", "FO Kavya Deshmukh [SIM]", "first_officer", "HYD", an101.id, 7.6, 5.5, 13.5, "on_duty"),
        ("CRW-HYD-03", "CC Lead Tanya Bose [SIM]", "cabin_lead", "HYD", an101.id, 6.0, 4.5, 15.0, "on_duty"),
        # Standby at HYD
        ("CRW-HYD-11", "Capt. Siddharth Kapoor [SIM]", "captain", "HYD", None, 1.0, 0.0, 16.0, "standby"),
        ("CRW-HYD-12", "FO Nikhil Menon [SIM]", "first_officer", "HYD", None, 0.5, 0.0, 15.5, "standby"),
        ("CRW-HYD-13", "CC Lead Rituja Sen [SIM]", "cabin_lead", "HYD", None, 0.5, 0.0, 14.5, "standby"),
        # On AN102 / AN201 at BOM
        ("CRW-BOM-01", "Capt. Rajeshwar Kulkarni [SIM]", "captain", "BOM", an102.id, 7.2, 5.0, 13.0, "on_duty"),
        ("CRW-BOM-02", "FO Pooja Sawant [SIM]", "first_officer", "BOM", an201.id, 5.5, 4.0, 14.0, "on_duty"),
        # Standby at BOM
        ("CRW-BOM-11", "Capt. Vikramaditya Joshi [SIM]", "captain", "BOM", None, 0.5, 0.0, 18.0, "standby"),
        ("CRW-BOM-12", "FO Aditya Gokhale [SIM]", "first_officer", "BOM", None, 0.5, 0.0, 16.0, "standby"),
        # On AN301 at VTZ + Standby at VTZ
        ("CRW-VTZ-01", "Capt. Harish Naidu [SIM]", "captain", "VTZ", an301.id, 8.2, 6.0, 12.5, "on_duty"),
        ("CRW-VTZ-11", "Capt. Madhavi Raju [SIM]", "captain", "VTZ", None, 0.0, 0.0, 17.0, "standby"),
        ("CRW-VTZ-12", "FO Pranav Varma [SIM]", "first_officer", "VTZ", None, 0.0, 0.0, 15.0, "standby"),
    ]
    for emp_id, name, role, airport, flt_id, duty_h, flt_h, rest_h, status in crew_spec:
        db.session.add(
            CrewMember(
                employee_id=emp_id,
                full_name=name,
                role=role,
                base_airport_code=airport,
                assigned_flight_id=flt_id,
                duty_start_at=base - timedelta(hours=duty_h) if duty_h > 0 else None,
                duty_hours_logged=duty_h,
                flight_hours_logged=flt_h,
                rest_hours_since_last=rest_h,
                status=status,
                is_simulated=True,
            )
        )

    db.session.add(
        AuditLog(
            actor="system",
            action="seed_initialized",
            entity_type="digital_twin",
            entity_id="HYD-BOM-VTZ",
            details_json='{"simulated": true, "airports": ["HYD", "BOM", "VTZ"]}',
        )
    )
    db.session.commit()
    return True
