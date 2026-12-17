let stateCache = null;

const ACTION_LABELS = {
  seed_initialized: "Demo Data Loaded",
  user_signup: "New User Signed Up",
  operator_login: "Signed In",
  operator_logout: "Signed Out",
  password_reset_requested: "Requested Password Reset",
  password_reset_completed: "Updated Password",
  profile_updated: "Updated Profile Settings",
  disruption_simulated: "Reported Flight Problem",
  recovery_plan_generated: "AI Created Recovery Plan",
  recovery_plan_approved_and_executed: "Approved & Applied Plan",
  recovery_plan_rejected: "Rejected Recovery Plan",
  recovery_plan_exported: "Exported Recovery Plan",
  manual_passenger_rebook: "Moved Passenger Manually",
  assistance_request_submitted: "Submitted Assistance Request",
  assistance_request_updated: "Updated Request Status",
  qr_link_generated: "Generated QR Check-In Link",
  whatsapp_notifications_dispatched: "Sent WhatsApp Alerts",
  passenger_qr_checkin: "Passenger Checked In (QR)",
  audit_report_exported: "Exported Audit Report",
  admin_updated_user: "Admin Updated User Role",
  demo_data_reset: "Reset Demo Data",
};

const PLAN_STATUS_LABELS = {
  pending_approval: "Waiting for Approval",
  approved: "Approved",
  executed: "Approved & Applied",
  rejected: "Rejected",
  demo_only: "Demo Preview Only (Not Saved)",
};

const BOOKING_STATUS_LABELS = {
  confirmed: "Confirmed",
  rebooked: "Moved to New Flight",
  checked_in: "Checked In",
  cancelled: "Cancelled",
};

const NOTIF_STATUS_LABELS = {
  mock_sent: "Demo Sent",
  sent: "Sent",
  failed: "Failed",
  pending: "Pending",
};

function getViewerRole() {
  const root = document.getElementById("dashboard-root");
  return root ? root.dataset.userRole || "guest" : "guest";
}

function getCsrfToken() {
  const meta = document.querySelector('meta[name="csrf-token"]');
  return meta ? meta.getAttribute("content") || "" : "";
}

function showAuthModal(pendingAction = "rebook", customMsg = null) {
  const modal = document.getElementById("auth-modal");
  const msgEl = document.getElementById("auth-modal-msg");
  const signInLink = document.getElementById("modal-signin-link");
  const signUpLink = document.getElementById("modal-signup-link");
  if (!modal) return;

  if (msgEl) {
    msgEl.textContent = customMsg || "Please sign in or create a free account to continue.";
  }
  const returnTarget = encodeURIComponent(`/?pending_action=${pendingAction}`);
  if (signInLink) signInLink.href = `/login?next=${returnTarget}`;
  if (signUpLink) signUpLink.href = `/signup?next=${returnTarget}`;
  modal.classList.remove("hidden");
}

function hideAuthModal() {
  document.getElementById("auth-modal")?.classList.add("hidden");
}

function showBanner(msg, type = "info") {
  const banner = document.getElementById("status-banner");
  const textEl = document.getElementById("status-banner-text");
  if (!banner || !textEl) return;
  textEl.textContent = msg;
  banner.classList.remove("hidden", "banner-success", "banner-error");
  if (type === "success") banner.classList.add("banner-success");
  if (type === "error") banner.classList.add("banner-error");
}

function hideBanner() {
  document.getElementById("status-banner")?.classList.add("hidden");
}

function sourceBadge(source) {
  if (source === "live") return '<span class="badge badge-live">Live Data</span>';
  if (source === "cache") return '<span class="badge badge-cache">Recent Cache</span>';
  return '<span class="badge badge-sim">Demo Data</span>';
}

function fmtTime(isoStr) {
  if (!isoStr) return "—";
  const normalized = /([zZ]|[+-]\d{2}:\d{2})$/.test(isoStr) ? isoStr : `${isoStr}Z`;
  const d = new Date(normalized);
  if (Number.isNaN(d.getTime())) return String(isoStr);
  return `${d.toISOString().slice(11, 16)} UTC`;
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text == null ? "" : String(text);
  return div.innerHTML;
}

function switchTab(tabName) {
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    const isTarget = btn.dataset.tab === tabName;
    btn.classList.toggle("active", isTarget);
    btn.setAttribute("aria-selected", isTarget ? "true" : "false");
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === `tab-${tabName}`);
  });
}

async function safeFetchJson(url, options = {}) {
  const headers = new Headers(options.headers || {});
  const method = (options.method || "GET").toUpperCase();
  if (method !== "GET" && method !== "HEAD") {
    const token = getCsrfToken();
    if (token) headers.set("X-CSRFToken", token);
  }
  const res = await fetch(url, {
    credentials: "same-origin",
    ...options,
    headers,
  });
  let data = {};
  try {
    data = await res.json();
  } catch {
    data = {};
  }
  return { ok: res.ok, status: res.status, data };
}

async function fetchOverview(showNotice = false) {
  try {
    const result = await safeFetchJson("/api/overview");
    if (!result.ok) {
      showBanner(result.data.error || "Could not load airport data. Please try refreshing.", "error");
      return;
    }
    stateCache = result.data;
    renderAll(result.data);
    if (showNotice) {
      showBanner("Airport weather, flights, and plans are up to date.", "success");
    }
  } catch {
    showBanner("Network error while loading data. Please check the server connection.", "error");
  }
}

function renderAll(data) {
  renderKpis(data);
  renderAirports(data);
  renderSimulatorSelects(data);
  renderCrewGateSnapshot(data);
  renderFlights(data);
  renderPlans(data);
  renderRequests(data);
  renderBookingsAndNotifications(data);
  renderAudit(data);
}

function renderKpis(data) {
  const flights = data.flights || [];
  const disrupted = flights.filter((f) => ["delayed", "cancelled", "diverted"].includes(f.status)).length;
  const pending = (data.plans || []).filter((p) => p.status === "pending_approval").length;
  const rebooked = data.stats?.rebooked_count ?? 0;

  document.getElementById("kpi-flights").textContent = flights.length;
  document.getElementById("kpi-disrupted").textContent = disrupted;
  document.getElementById("kpi-pending").textContent = pending;
  document.getElementById("kpi-rebooked").textContent = rebooked;
  document.getElementById("kpi-fdtl").textContent = `${data.fdtl_limits.max_duty_hours} hrs`;

  const countPill = document.getElementById("plans-tab-count");
  if (countPill) {
    countPill.textContent = String(pending);
    countPill.classList.toggle("hidden", pending === 0);
  }
}

function renderAirports(data) {
  const container = document.getElementById("airport-cards");
  container.innerHTML = (data.airports || [])
    .map((ap) => {
      const wx = data.weather[ap.code] || {};
      const tel = data.telemetry[ap.code] || {};
      return `
        <div class="card">
          <div class="card-header">
            <div>
              <h3>${escapeHtml(ap.city)} (${escapeHtml(ap.code)})</h3>
              <p class="muted small" style="margin:0.15rem 0 0;">${escapeHtml(ap.name)}</p>
            </div>
            ${sourceBadge(wx.source)}
          </div>
          <div class="airport-stat">
            <span class="muted">Weather</span>
            <strong>${escapeHtml(wx.condition || "N/A")} (${wx.temp_c ?? "—"}&deg;C)</strong>
          </div>
          <div class="airport-stat">
            <span class="muted">Wind Speed</span>
            <span>${wx.wind_kmh ?? "—"} km/h</span>
          </div>
          <div class="airport-stat">
            <span class="muted">Flights Nearby</span>
            <span><strong>${tel.aircraft_count ?? 0}</strong> planes ${sourceBadge(tel.source)}</span>
          </div>
        </div>
      `;
    })
    .join("");
}

function renderSimulatorSelects(data) {
  const simSelect = document.getElementById("sim-flight");
  const prevVal = simSelect.value;
  simSelect.innerHTML = (data.flights || [])
    .map(
      (f) =>
        `<option value="${f.id}">${escapeHtml(f.flight_number)}: ${f.origin_code} &rarr; ${f.destination_code} (${escapeHtml(f.status)})</option>`
    )
    .join("");
  if (prevVal && Array.from(simSelect.options).some((opt) => opt.value === prevVal)) {
    simSelect.value = prevVal;
  }

  const reqFlight = document.getElementById("req-target-flight");
  if (reqFlight) {
    reqFlight.innerHTML =
      `<option value="">Any available flight</option>` +
      (data.flights || [])
        .filter((f) => !["cancelled", "diverted"].includes(f.status))
        .map(
          (f) =>
            `<option value="${f.id}">${escapeHtml(f.flight_number)}: ${f.origin_code} &rarr; ${f.destination_code} (${f.seats_available} seats open)</option>`
        )
        .join("");
  }

  const rbBooking = document.getElementById("rebook-booking");
  if (rbBooking) {
    rbBooking.innerHTML = (data.bookings || [])
      .map(
        (b) =>
          `<option value="${b.id}">${escapeHtml(b.pnr)} &mdash; ${escapeHtml(b.passenger_name)} (on ${escapeHtml(b.flight_number)})</option>`
      )
      .join("");
  }

  const rbFlight = document.getElementById("rebook-flight");
  if (rbFlight) {
    rbFlight.innerHTML = (data.flights || [])
      .filter((f) => !["cancelled", "diverted"].includes(f.status))
      .map(
        (f) =>
          `<option value="${f.id}">${escapeHtml(f.flight_number)}: ${f.origin_code} &rarr; ${f.destination_code} (${f.seats_available} seats open)</option>`
      )
      .join("");
  }
}

function renderCrewGateSnapshot(data) {
  const el = document.getElementById("crew-gate-snapshot");
  const onDutyCrew = (data.crew || []).filter((c) => c.assigned_flight_id !== null);
  const availGates = (data.gates || []).filter((g) => g.status === "available");

  el.innerHTML = `
    <div class="snapshot-row">
      <strong>Active Crew Working Today (${onDutyCrew.length})</strong>
      <div class="muted small" style="margin-top:0.35rem;">
        ${onDutyCrew
          .slice(0, 5)
          .map(
            (c) =>
              `<div>&bull; ${escapeHtml(c.full_name)} (${escapeHtml(c.role.replace("_", " "))}): ${c.duty_hours_logged}h worked, ${c.rest_hours_since_last}h rest</div>`
          )
          .join("")}
      </div>
    </div>
    <div class="snapshot-row">
      <strong>Free Backup Gates (${availGates.length})</strong>
      <div class="muted small" style="margin-top:0.35rem;">
        ${availGates.length ? availGates.map((g) => `${escapeHtml(g.airport_code)} Gate ${escapeHtml(g.gate_code)}`).join(" &bull; ") : "No free gates available"}
      </div>
    </div>
  `;
}

function renderFlights(data) {
  const badge = document.getElementById("schedule-source-badge");
  if (badge) {
    badge.innerHTML = sourceBadge(data.schedule_feed_meta?.source);
  }

  const filterEl = document.getElementById("flight-airport-filter");
  const airportFilter = filterEl ? filterEl.value : "ALL";
  const flights = (data.flights || []).filter(
    (f) => airportFilter === "ALL" || f.origin_code === airportFilter || f.destination_code === airportFilter
  );

  const tbody = document.getElementById("flights-tbody");
  if (!flights.length) {
    tbody.innerHTML = `<tr><td colspan="9" class="muted">No flights match this airport filter.</td></tr>`;
    return;
  }

  tbody.innerHTML = flights
    .map(
      (f) => `
      <tr>
        <td><strong>${escapeHtml(f.flight_number)}</strong></td>
        <td>${escapeHtml(f.origin_code)} &rarr; ${escapeHtml(f.destination_code)}</td>
        <td>${escapeHtml(f.aircraft_type)}</td>
        <td>${escapeHtml(f.gate_code || "TBA")}</td>
        <td>${fmtTime(f.scheduled_dep)}</td>
        <td>${fmtTime(f.estimated_dep)}</td>
        <td>${f.delay_minutes > 0 ? `<span class="text-warn">+${f.delay_minutes} min</span>` : "On Time"}</td>
        <td><span class="badge badge-${escapeHtml(f.status)}">${escapeHtml(f.status)}</span></td>
        <td>${f.seats_available} of ${f.seat_capacity}</td>
      </tr>
    `
    )
    .join("");
}

function renderDemoPreview(demo) {
  const box = document.getElementById("demo-result-container");
  if (!box) return;
  const actions = (demo.plan?.prioritized_actions || [])
    .map(
      (a) => `
      <li class="action-item">
        <div><strong>Step ${a.priority}: ${escapeHtml(a.title)}</strong> <span class="badge">${escapeHtml(a.category)}</span></div>
        <div class="small muted">${escapeHtml(a.description)}</div>
      </li>
    `
    )
    .join("");

  box.classList.remove("hidden");
  box.innerHTML = `
    <div class="card plan-card" style="border-left-color: var(--warn);">
      <div class="card-header">
        <div>
          <h3>Demo Result (Not Saved) &mdash; Flight ${escapeHtml(demo.flight_number)}</h3>
          <span class="muted small">Nothing was saved to the database and no WhatsApp messages were sent.</span>
        </div>
        <span class="badge badge-sim">Demo Preview Only</span>
      </div>
      <p>${escapeHtml(demo.summary)}</p>
      <div class="findings-grid">
        <div class="finding-box"><span>Later Flights Impacted</span><strong>${demo.agent_findings?.flight_delay?.downstream_flights?.length ?? 0}</strong></div>
        <div class="finding-box"><span>Missed Connections</span><strong>${demo.agent_findings?.passenger?.missed_connection_count ?? 0} passengers</strong></div>
        <div class="finding-box"><span>Gate Conflicts Found</span><strong>${demo.agent_findings?.gate?.conflict_count ?? 0}</strong></div>
        <div class="finding-box"><span>Bags Rerouted / Held</span><strong>${(demo.agent_findings?.baggage?.reroute_count ?? 0) + (demo.agent_findings?.baggage?.hold_count ?? 0)}</strong></div>
        <div class="finding-box"><span>Crew Over Time Limit</span><strong>${demo.agent_findings?.crew?.violation_count ?? 0}</strong></div>
      </div>
      <ul class="action-list">${actions}</ul>
    </div>
  `;
}

function renderPlans(data) {
  const container = document.getElementById("plans-container");
  const plans = data.plans || [];
  const role = getViewerRole();
  const isStaff = role === "operator" || role === "admin";

  if (!plans.length) {
    container.innerHTML = `
      <div class="card">
        <h3>No Saved Recovery Plans Yet</h3>
        <p class="muted">Guests can run the <strong>Demo Preview</strong> on Overview &amp; Flights. Signed-in operators can save plans here for approval.</p>
      </div>
    `;
    return;
  }

  container.innerHTML = plans
    .map((p) => {
      const actions = (p.plan?.prioritized_actions || [])
        .map(
          (a) => `
          <li class="action-item">
            <div><strong>Step ${a.priority}: ${escapeHtml(a.title)}</strong> <span class="badge">${escapeHtml(a.category)}</span></div>
            <div class="small muted">${escapeHtml(a.description)}</div>
            <div class="small" style="color:var(--ok); margin-top:0.2rem;">Benefit: ${escapeHtml(a.estimated_impact)}</div>
          </li>
        `
        )
        .join("");

      const statusLabel = PLAN_STATUS_LABELS[p.status] || p.status;
      const severity = p.plan?.overall_severity || "medium";

      let controls = "";
      if (p.status === "pending_approval") {
        controls = `
          <div style="display:flex; gap:0.65rem; margin-top:0.9rem; flex-wrap:wrap;">
            <button type="button" class="btn btn-success" data-approve-plan="${p.id}">Approve &amp; Apply Plan</button>
            <button type="button" class="btn btn-danger-outline" data-toggle-reject="${p.id}">Reject Plan</button>
            ${isStaff ? `<a href="/api/plans/${p.id}/export" class="btn btn-outline">Export Plan JSON</a>` : ""}
          </div>
          <div id="reject-box-${p.id}" class="reject-box hidden">
            <label class="field">
              <span class="field-label">Why are you rejecting this plan?</span>
              <input type="text" id="reject-reason-${p.id}" value="Staff will handle manually" />
            </label>
            <div style="display:flex; gap:0.5rem; flex-wrap:wrap;">
              <button type="button" class="btn btn-danger btn-sm" data-confirm-reject="${p.id}">Confirm Reject</button>
              <button type="button" class="btn btn-outline btn-sm" data-cancel-reject="${p.id}">Cancel</button>
            </div>
          </div>
        `;
      } else {
        controls = `
          <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem; margin-top:0.75rem;">
            <p class="small muted" style="margin:0;">Decision recorded by <strong>${escapeHtml(p.approved_by || "Staff")}</strong> &bull; Outcome: <strong>${escapeHtml(statusLabel)}</strong>${p.rejection_reason ? ` (${escapeHtml(p.rejection_reason)})` : ""}</p>
            ${isStaff ? `<a href="/api/plans/${p.id}/export" class="btn btn-outline btn-sm">Export Plan JSON</a>` : ""}
          </div>
        `;
      }

      return `
        <div class="card plan-card">
          <div class="card-header">
            <div>
              <h3>Recovery Plan #${p.id} &mdash; Flight ${escapeHtml(p.flight_number || "")}</h3>
              <span class="muted small">Generated using: ${escapeHtml(p.fallback_tier.replaceAll("_", " "))}</span>
            </div>
            <div style="display:flex; gap:0.4rem; flex-wrap:wrap;">
              <span class="badge badge-${escapeHtml(severity)}">${escapeHtml(severity)} priority</span>
              <span class="badge badge-${escapeHtml(p.status)}">${escapeHtml(statusLabel)}</span>
            </div>
          </div>
          <p>${escapeHtml(p.summary)}</p>
          <div class="findings-grid">
            <div class="finding-box"><span>Later Flights Impacted</span><strong>${p.agent_findings?.flight_delay?.downstream_flights?.length ?? 0}</strong></div>
            <div class="finding-box"><span>Missed Connections</span><strong>${p.agent_findings?.passenger?.missed_connection_count ?? 0} passengers</strong></div>
            <div class="finding-box"><span>Gate Conflicts Found</span><strong>${p.agent_findings?.gate?.conflict_count ?? 0}</strong></div>
            <div class="finding-box"><span>Bags Rerouted / Held</span><strong>${(p.agent_findings?.baggage?.reroute_count ?? 0) + (p.agent_findings?.baggage?.hold_count ?? 0)}</strong></div>
            <div class="finding-box"><span>Crew Over Time Limit</span><strong>${p.agent_findings?.crew?.violation_count ?? 0}</strong></div>
          </div>
          <ul class="action-list">${actions}</ul>
          ${controls}
        </div>
      `;
    })
    .join("");
}

function renderRequests(data) {
  const listEl = document.getElementById("requests-list");
  if (!listEl) return;
  const role = getViewerRole();
  if (role === "guest") {
    listEl.innerHTML = `<div class="snapshot-row muted">Sign in or create an account to submit and track your rebooking or assistance requests.</div>`;
    return;
  }
  const items = data.requests || [];
  if (!items.length) {
    listEl.innerHTML = `<div class="snapshot-row muted">No requests submitted yet.</div>`;
    return;
  }
  const isStaff = role === "operator" || role === "admin";
  listEl.innerHTML = items
    .map(
      (r) => `
      <div class="notif-card">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:0.5rem;">
          <strong>#${r.id} &bull; ${escapeHtml(r.request_type.replaceAll("_", " "))} ${r.pnr ? `(${escapeHtml(r.pnr)})` : ""}</strong>
          <span class="badge badge-${escapeHtml(r.status)}">${escapeHtml(r.status)}</span>
        </div>
        <div class="small muted">${escapeHtml(r.user_name || r.user_email || "")} ${r.target_flight_number ? `&rarr; Preferred: ${escapeHtml(r.target_flight_number)}` : ""}</div>
        <div class="notif-body">${escapeHtml(r.notes)}</div>
        ${
          isStaff && r.status === "pending"
            ? `<div style="display:flex; gap:0.4rem;">
                 <button type="button" class="btn btn-success btn-sm" data-req-status="${r.id}:approved">Approve</button>
                 <button type="button" class="btn btn-danger-outline btn-sm" data-req-status="${r.id}:declined">Decline</button>
               </div>`
            : ""
        }
      </div>
    `
    )
    .join("");
}

function renderBookingsAndNotifications(data) {
  const bBody = document.getElementById("bookings-tbody");
  const role = getViewerRole();
  const bookings = data.bookings || [];

  if (role === "guest") {
    bBody.innerHTML = `<tr><td colspan="6" class="muted">Sign in to view your bookings and generate QR check-in passes.</td></tr>`;
  } else if (!bookings.length) {
    bBody.innerHTML = `<tr><td colspan="6" class="muted">No personal bookings linked to your account.</td></tr>`;
  } else {
    bBody.innerHTML = bookings
      .map(
        (b) => `
        <tr>
          <td><strong>${escapeHtml(b.pnr)}</strong></td>
          <td>${escapeHtml(b.passenger_name)} <span class="muted small">(${escapeHtml(b.loyalty_tier)})</span></td>
          <td>${escapeHtml(b.flight_number)}</td>
          <td>${escapeHtml(b.rebooked_flight_number || b.connecting_flight_number || "None")}</td>
          <td><span class="badge badge-${escapeHtml(b.booking_status)}">${escapeHtml(BOOKING_STATUS_LABELS[b.booking_status] || b.booking_status)}</span></td>
          <td><button type="button" class="btn btn-soft btn-sm" data-qr-booking="${b.id}">View QR Pass</button></td>
        </tr>
      `
      )
      .join("");
  }

  const nList = document.getElementById("notifications-list");
  const notifs = data.notifications || [];
  if (role === "guest") {
    nList.innerHTML = `<div class="snapshot-row muted">Sign in to view WhatsApp flight notifications sent to your account.</div>`;
    return;
  }
  if (!notifs.length) {
    nList.innerHTML = `<div class="snapshot-row muted">No WhatsApp alerts have been sent yet.</div>`;
    return;
  }

  nList.innerHTML = notifs
    .map(
      (n) => `
      <div class="notif-card">
        <div style="display:flex; justify-content:space-between; align-items:center; gap:0.5rem;">
          <strong>${escapeHtml(n.passenger_name || n.recipient)}</strong>
          <span class="badge badge-${escapeHtml(n.status)}">${escapeHtml(NOTIF_STATUS_LABELS[n.status] || n.status)}</span>
        </div>
        <div class="small muted">${escapeHtml(n.recipient)}</div>
        <div class="notif-body">${escapeHtml(n.body)}</div>
        ${n.checkin_url ? `<a href="${escapeHtml(n.checkin_url)}" target="_blank" rel="noopener" class="btn btn-outline btn-sm">Open Passenger QR Link</a>` : ""}
      </div>
    `
    )
    .join("");
}

function renderAudit(data) {
  const tbody = document.getElementById("audit-tbody");
  const role = getViewerRole();
  if (role !== "operator" && role !== "admin") {
    tbody.innerHTML = `<tr><td colspan="5" class="muted">Sign in as an operator or administrator to view and export audit history.</td></tr>`;
    return;
  }
  const logs = data.audit_logs || [];
  tbody.innerHTML = logs
    .map(
      (a) => `
      <tr>
        <td>${fmtTime(a.created_at)}</td>
        <td>${escapeHtml(a.actor)}</td>
        <td><span class="badge">${escapeHtml(ACTION_LABELS[a.action] || a.action)}</span></td>
        <td>${escapeHtml(a.entity_type)} #${escapeHtml(a.entity_id)}</td>
        <td class="small muted">${escapeHtml(JSON.stringify(a.details))}</td>
      </tr>
    `
    )
    .join("");
}

async function approvePlan(planId, btnEl) {
  if (getViewerRole() === "guest") {
    showAuthModal("plans");
    return;
  }
  if (btnEl) {
    btnEl.disabled = true;
    btnEl.textContent = "Applying Plan...";
  }
  try {
    const result = await safeFetchJson(`/api/plans/${planId}/approve`, { method: "POST" });
    if (result.status === 401) {
      showAuthModal("plans");
      return;
    }
    if (!result.ok) {
      showBanner(result.data.error || "Could not approve plan.", "error");
      return;
    }
    const count = result.data.executed?.notifications_dispatched ?? 0;
    showBanner(`Plan #${planId} approved and applied! ${count} WhatsApp alert(s) prepared with QR boarding passes.`, "success");
    await fetchOverview();
  } catch {
    showBanner("Error while approving plan. Please try again.", "error");
  } finally {
    if (btnEl) {
      btnEl.disabled = false;
      btnEl.textContent = "Approve & Apply Plan";
    }
  }
}

async function rejectPlan(planId, reason) {
  if (getViewerRole() === "guest") {
    showAuthModal("plans");
    return;
  }
  const cleanReason = (reason || "").trim();
  if (cleanReason.length < 3) {
    showBanner("Please enter a short reason (at least 3 characters) to reject the plan.", "error");
    return;
  }
  try {
    const result = await safeFetchJson(`/api/plans/${planId}/reject`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ reason: cleanReason }),
    });
    if (result.status === 401) {
      showAuthModal("plans");
      return;
    }
    if (!result.ok) {
      showBanner(result.data.error || "Could not reject plan.", "error");
      return;
    }
    showBanner(`Plan #${planId} was rejected. No flights or passengers were changed.`, "info");
    await fetchOverview();
  } catch {
    showBanner("Error while rejecting plan. Please try again.", "error");
  }
}

function applyDemoPreset(flightNumber, type, delayMins, cause) {
  if (!stateCache || !stateCache.flights) return;
  const target = stateCache.flights.find((f) => f.flight_number === flightNumber) || stateCache.flights[0];
  if (!target) return;

  document.getElementById("sim-flight").value = String(target.id);
  const typeSel = document.getElementById("sim-type");
  typeSel.value = type;
  typeSel.dispatchEvent(new Event("change"));
  if (type === "delay") {
    document.getElementById("sim-delay").value = String(delayMins);
  }
  document.getElementById("sim-cause").value = cause;
  showBanner(`Loaded example for ${target.flight_number}. Click "Run Demo Preview" or "Save & Create Recovery Plan".`, "info");
}

function buildSimPayload() {
  const typeSel = document.getElementById("sim-type");
  return {
    flight_id: Number(document.getElementById("sim-flight").value),
    disruption_type: typeSel.value,
    cause: document.getElementById("sim-cause").value,
    delay_minutes: typeSel.value === "delay" ? Number(document.getElementById("sim-delay").value) : 0,
    diversion_airport_code: typeSel.value === "diversion" ? document.getElementById("sim-diversion").value : null,
  };
}

document.addEventListener("DOMContentLoaded", () => {
  // Tabs
  document.querySelectorAll(".tab-btn").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  // Restore pending action tab after login/signup redirect
  const params = new URLSearchParams(window.location.search);
  const pending = params.get("pending_action");
  if (pending && ["ops", "plans", "rebook", "audit"].includes(pending)) {
    switchTab(pending);
    showBanner("You are now signed in! You can continue your action below.", "success");
  } else if (window.location.hash === "#rebook") {
    switchTab("rebook");
  }

  // Modal close
  document.getElementById("modal-cancel-btn")?.addEventListener("click", hideAuthModal);
  document.getElementById("auth-modal")?.addEventListener("click", (e) => {
    if (e.target.id === "auth-modal") hideAuthModal();
  });

  // Clickable KPI card -> Recovery Plans tab
  document.getElementById("kpi-pending-card")?.addEventListener("click", () => switchTab("plans"));

  // Guide toggle
  const toggleGuideBtn = document.getElementById("toggle-guide-btn");
  const guideSteps = document.getElementById("guide-steps");
  if (toggleGuideBtn && guideSteps) {
    toggleGuideBtn.addEventListener("click", () => {
      const hidden = guideSteps.classList.toggle("hidden");
      toggleGuideBtn.textContent = hidden ? "Show Guide" : "Hide Guide";
    });
  }

  document.getElementById("status-banner-close")?.addEventListener("click", hideBanner);
  document.getElementById("flight-airport-filter")?.addEventListener("change", () => {
    if (stateCache) renderFlights(stateCache);
  });

  document.getElementById("preset-delay-btn")?.addEventListener("click", () =>
    applyDemoPreset("AN101", "delay", 90, "Heavy rain and strong winds in Mumbai")
  );
  document.getElementById("preset-cancel-btn")?.addEventListener("click", () =>
    applyDemoPreset("AN301", "cancellation", 0, "Technical aircraft inspection needed")
  );

  const typeSel = document.getElementById("sim-type");
  typeSel?.addEventListener("change", () => {
    document.getElementById("delay-group").classList.toggle("hidden", typeSel.value !== "delay");
    document.getElementById("diversion-group").classList.toggle("hidden", typeSel.value !== "diversion");
  });

  // Guest-accessible stateless Demo Preview
  document.getElementById("sim-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const btn = document.getElementById("sim-demo-btn");
    btn.disabled = true;
    btn.textContent = "Running Demo...";
    try {
      const result = await safeFetchJson("/api/disruptions/demo", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildSimPayload()),
      });
      if (!result.ok) {
        showBanner(result.data.error || "Could not run demo preview.", "error");
      } else {
        renderDemoPreview(result.data);
        showBanner("Demo simulation finished on screen. Nothing was saved or sent.", "info");
      }
    } catch {
      showBanner("Network error while running demo preview.", "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Run Demo Preview (Not Saved)";
    }
  });

  // Protected: Save & Create Recovery Plan
  document.getElementById("sim-save-btn")?.addEventListener("click", async () => {
    if (getViewerRole() === "guest") {
      showAuthModal("ops");
      return;
    }
    const btn = document.getElementById("sim-save-btn");
    btn.disabled = true;
    btn.textContent = "Saving Plan...";
    try {
      const result = await safeFetchJson("/api/disruptions/simulate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildSimPayload()),
      });
      if (result.status === 401) {
        showAuthModal("ops");
        return;
      }
      if (!result.ok) {
        showBanner(result.data.error || "Could not save recovery plan.", "error");
      } else {
        if (stateCache && result.data.plan) {
          stateCache.plans = [result.data.plan, ...(stateCache.plans || [])];
          renderPlans(stateCache);
          renderKpis(stateCache);
        }
        showBanner(
          `Recovery Plan #${result.data.plan.id} saved! Review the steps below and click "Approve & Apply Plan" when ready.`,
          "success"
        );
        switchTab("plans");
        await fetchOverview();
      }
    } catch {
      showBanner("Network error while saving recovery plan.", "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Save & Create Recovery Plan";
    }
  });

  // Plan action delegation (approve / reject)
  document.getElementById("plans-container")?.addEventListener("click", (e) => {
    const approveBtn = e.target.closest("[data-approve-plan]");
    if (approveBtn) {
      approvePlan(Number(approveBtn.dataset.approvePlan), approveBtn);
      return;
    }
    const toggleRejectBtn = e.target.closest("[data-toggle-reject]");
    if (toggleRejectBtn) {
      if (getViewerRole() === "guest") {
        showAuthModal("plans");
        return;
      }
      const id = toggleRejectBtn.dataset.toggleReject;
      document.getElementById(`reject-box-${id}`)?.classList.remove("hidden");
      return;
    }
    const cancelRejectBtn = e.target.closest("[data-cancel-reject]");
    if (cancelRejectBtn) {
      const id = cancelRejectBtn.dataset.cancelReject;
      document.getElementById(`reject-box-${id}`)?.classList.add("hidden");
      return;
    }
    const confirmRejectBtn = e.target.closest("[data-confirm-reject]");
    if (confirmRejectBtn) {
      const id = Number(confirmRejectBtn.dataset.confirmReject);
      const reason = document.getElementById(`reject-reason-${id}`)?.value || "";
      rejectPlan(id, reason);
    }
  });

  // Assistance / Rebooking Request form
  document.getElementById("assistance-request-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (getViewerRole() === "guest") {
      showAuthModal("rebook");
      return;
    }
    const btn = document.getElementById("req-submit-btn");
    btn.disabled = true;
    btn.textContent = "Submitting...";
    try {
      const flightVal = document.getElementById("req-target-flight")?.value;
      const result = await safeFetchJson("/api/requests", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          request_type: document.getElementById("req-type").value,
          pnr: document.getElementById("req-pnr").value || null,
          target_flight_id: flightVal ? Number(flightVal) : null,
          notes: document.getElementById("req-notes").value,
        }),
      });
      if (result.status === 401) {
        showAuthModal("rebook");
        return;
      }
      if (!result.ok) {
        showBanner(result.data.error || "Could not submit request.", "error");
      } else {
        showBanner(`Request #${result.data.request.id} submitted! You can track it under My Requests.`, "success");
        document.getElementById("req-notes").value = "";
        await fetchOverview();
      }
    } catch {
      showBanner("Network error while submitting request.", "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Submit Request";
    }
  });

  // Operator request status update & QR pass generation
  document.getElementById("tab-rebook")?.addEventListener("click", async (e) => {
    const reqBtn = e.target.closest("[data-req-status]");
    if (reqBtn) {
      const [reqId, status] = reqBtn.dataset.reqStatus.split(":");
      const res = await safeFetchJson(`/api/requests/${reqId}/status`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status }),
      });
      if (!res.ok) {
        showBanner(res.data.error || "Could not update request.", "error");
      } else {
        showBanner(`Request #${reqId} marked as ${status}.`, "success");
        await fetchOverview();
      }
      return;
    }
    const qrBtn = e.target.closest("[data-qr-booking]");
    if (qrBtn) {
      if (getViewerRole() === "guest") {
        showAuthModal("rebook");
        return;
      }
      const bookingId = qrBtn.dataset.qrBooking;
      const res = await safeFetchJson(`/api/bookings/${bookingId}/qr`, { method: "POST" });
      if (res.status === 401) {
        showAuthModal("rebook");
        return;
      }
      if (!res.ok) {
        showBanner(res.data.error || "Could not generate QR pass link.", "error");
        return;
      }
      window.open(res.data.checkin_url, "_blank", "noopener");
      showBanner(`Generated QR Check-In Pass for ${res.data.pnr}.`, "success");
    }
  });

  // Manual rebooking (operator/admin)
  document.getElementById("manual-rebook-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (getViewerRole() === "guest") {
      showAuthModal("rebook");
      return;
    }
    const btn = document.getElementById("rebook-submit");
    btn.disabled = true;
    btn.textContent = "Moving...";
    try {
      const result = await safeFetchJson("/api/rebook/manual", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          booking_id: Number(document.getElementById("rebook-booking").value),
          target_flight_id: Number(document.getElementById("rebook-flight").value),
        }),
      });
      if (!result.ok) {
        showBanner(result.data.error || "Could not move passenger to that flight.", "error");
      } else {
        showBanner(`Booking ${result.data.booking.pnr} was moved to the new flight.`, "success");
        await fetchOverview();
      }
    } catch {
      showBanner("Network error while moving passenger.", "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Move Passenger";
    }
  });

  document.getElementById("refresh-btn")?.addEventListener("click", () => fetchOverview(true));

  document.getElementById("download-csv-btn")?.addEventListener("click", async () => {
    if (getViewerRole() === "guest") {
      showAuthModal("audit");
      return;
    }
    try {
      const res = await fetch("/api/audit/export.csv", { credentials: "same-origin" });
      if (res.status === 401) {
        showAuthModal("audit");
        return;
      }
      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        showBanner(errData.error || "Only operators or admins can download audit CSV reports.", "error");
        return;
      }
      const blob = await res.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "aeronexus_audit_report.csv";
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      showBanner("Downloaded activity history report (aeronexus_audit_report.csv).", "success");
    } catch {
      showBanner("Network error while downloading the CSV report.", "error");
    }
  });

  document.getElementById("reset-btn")?.addEventListener("click", async () => {
    if (getViewerRole() === "guest") {
      showAuthModal("ops");
      return;
    }
    const btn = document.getElementById("reset-btn");
    btn.disabled = true;
    btn.textContent = "Resetting...";
    try {
      const result = await safeFetchJson("/api/seed/reset", { method: "POST" });
      if (result.status === 401) {
        showAuthModal("ops");
        return;
      }
      if (!result.ok) {
        showBanner(result.data.error || "Could not reset demo data.", "error");
      } else {
        showBanner("Demo data has been reset to the starting flight schedule.", "success");
        switchTab("ops");
        await fetchOverview();
      }
    } catch {
      showBanner("Network error while resetting demo data.", "error");
    } finally {
      btn.disabled = false;
      btn.textContent = "Reset Demo Data";
    }
  });

  fetchOverview();
});
