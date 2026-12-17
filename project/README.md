# AeroNexus

**AeroNexus** is a Generative AI airport disruption management and recovery platform built for **Hyderabad (HYD)**, **Mumbai (BOM)**, and **Visakhapatnam (VTZ)** operations covering flight **delays**, **cancellations**, and **diversions**.

> **Simulated Data Notice:** All seeded flights, passengers, bookings, gates, baggage, crew records, and fallback telemetry/weather feeds are explicitly tagged `is_simulated=True` / `SIMULATED`.

---

## Tech Stack

- **Backend:** Python, Flask (App Factory + Blueprints), Waitress / Gunicorn WSGI
- **Database:** SQLAlchemy 2.x (SQLite locally, PostgreSQL-ready via `DATABASE_URL`)
- **AI Orchestration:** LangGraph sequential `StateGraph` with shared `DisruptionState` (`TypedDict`)
- **LLM:** Groq (`llama-3.3-70b-versatile`) with retry, fallback model (`llama-3.1-8b-instant`), and deterministic rule-based plan fallback
- **Integrations:** OpenSky Network telemetry, Flight Schedule API adapter, Open-Meteo Weather API — each with strict HTTP timeouts, TTL caching, and automatic fallback to simulated seed data
- **Notifications & Check-In:** Twilio WhatsApp Sandbox (with automatic mock mode) + inline SVG QR check-in passes
- **Frontend:** Responsive HTML/CSS/JS Operations Dashboard

---

## 6-Agent Sequential LangGraph Pipeline

```text
START -> Flight Delay -> Passenger -> Gate -> Baggage -> Crew (FDTL) -> Resolution -> END
```

1. **Flight Delay Agent** (`aeronexus/agents/flight_delay.py`): Computes severity (`low|medium|high|critical`), cause summary, and propagated turnaround delays across downstream aircraft rotations.
2. **Passenger Agent** (`aeronexus/agents/passenger.py`): Identifies affected passengers, detects missed connections against configurable `MIN_CONNECTION_MINUTES`, and matches eligible rebooking flights with open seats prioritized by loyalty tier and special assistance.
3. **Gate Agent** (`aeronexus/agents/gate.py`): Detects overlapping gate occupancy windows and aircraft size mismatches; assigns conflict-free compatible gates.
4. **Baggage Agent** (`aeronexus/agents/baggage.py`): Flags bags for `reroute`, `hold`, or `monitor_transfer` based on passenger rebookings and flight status.
5. **Crew Agent** (`aeronexus/agents/crew.py`): Audits crew duty/flight/rest hours against configurable FDTL limits (`FDTL_MAX_DUTY_HOURS`, `FDTL_MAX_FLIGHT_HOURS`, `FDTL_MIN_REST_HOURS`, `FDTL_WARNING_THRESHOLD_HOURS`) and matches rested standby replacements.
6. **Resolution Agent** (`aeronexus/agents/resolution.py`): Synthesizes all findings into a `RecoveryPlanSchema`-validated JSON plan (`requires_operator_approval = true`).

### Human-in-the-Loop Safety Gate
No rebookings, gate reassignments, crew swaps, schedule updates, or WhatsApp messages are executed until an authenticated **operator** or **admin** clicks **Approve & Apply Plan** (`POST /api/plans/<id>/approve`).

---

## Access Control, Guest Mode & Roles

AeroNexus supports instant read-only **Guest Access** at `/` alongside authenticated role-based operations:

| Role | What They Can Do |
|---|---|
| **Guest** (not signed in) | View homepage overview, live flight schedule (`HYD`, `BOM`, `VTZ`), weather & telemetry, view-only dashboard, and run the **stateless Demo Simulator** (`POST /api/disruptions/demo` — nothing saved or sent). |
| **User** (Passenger via `/signup`) | Everything guests can do + submit rebooking/assistance requests (`POST /api/requests`), view **only their own** requests & notifications (`/my-requests`), generate/open their QR check-in passes, and edit `/profile`. |
| **Operator** | Everything above + save recovery analyses (`POST /api/disruptions/simulate`), approve/reject recovery plans, execute manual rebookings, dispatch WhatsApp alerts, and export plans/audit CSV reports. |
| **Admin** | Everything above + manage user accounts/roles (`/admin/users`) and view all system audit logs. |

### Security Features
- **Flask-Login** session management (`HttpOnly`, `SameSite=Lax`, Remember Me cookie support)
- **CSRF Protection** (`Flask-WTF` `CSRFProtect`) on all HTML forms and JSON write APIs (`X-CSRFToken`)
- **Login Rate Limiting** (protects `/login` against brute-force attempts)
- **Password Hashing** (`werkzeug.security`) + dev mock email password reset (`/forgot-password`, `/reset-password/<token>`)
- **Unauthenticated API Writes**: Return HTTP `401` JSON; insufficient role returns `403` JSON; UI prompts guests with a Sign In / Sign Up modal that returns them to their intended action after login.

---

## Local Setup & Running

1. **Create and activate a virtual environment, then install dependencies:**
   ```bash
   python -m venv .venv
   # Windows:
   .\.venv\Scripts\activate
   # Linux/macOS:
   source .venv/bin/activate

   pip install -r requirements.txt
   ```

2. **Configure environment variables:**
   Copy `.env.example` to `.env` and set your secrets (`SECRET_KEY`, optional `GROQ_API_KEY`, optional `TWILIO_*`, optional `DATABASE_URL`).

3. **Run the application:**
   ```bash
   python run.py
   ```
   Open `http://127.0.0.1:5000` and sign in using `OPERATOR_DEFAULT_USERNAME` / `OPERATOR_DEFAULT_PASSWORD` from `.env` (defaults in `.env.example`: `ops_admin` / `AeroNexusOps!2026`).

---

## Running Tests

```bash
python -m pytest -v
```

Test coverage includes:
- `tests/test_data_layer.py`: SQLAlchemy digital twin models, PostgreSQL URL normalization, and seed integrity
- `tests/test_integrations.py`: OpenSky, Flight Schedule, and Weather timeouts, TTL cache hits, and simulated fallbacks
- `tests/test_agents.py`: Deterministic logic and edge cases for all 6 agents
- `tests/test_workflow_and_llm.py`: Full sequential LangGraph run, Groq invalid JSON retry, fallback model switching, and total outage rule-based fallback
- `tests/test_api_and_auth.py`: Operator login enforcement, Pydantic input validation, and human-in-the-loop approval/rejection gates
- `tests/test_notifications_and_qr.py`: Twilio/mock WhatsApp dispatch, inline SVG QR check-in passes (`/checkin/<token>`), and CSV audit export (`/api/audit/export.csv`)

---

## Production Deployment

AeroNexus includes production deployment artifacts:
- **`wsgi.py`** & **`Procfile`**: `gunicorn wsgi:app --bind 0.0.0.0:$PORT --workers 2 --threads 4 --timeout 60`
- **`render.yaml`**: Render Blueprint provisioning web service + PostgreSQL database with `/health` health check
- **`Dockerfile`**: Containerized deployment image
- **`run.py`**: Waitress WSGI runner for Windows/local production serving
