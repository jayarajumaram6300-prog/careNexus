/* careNexus Frontend Application Logic */
(function () {
  "use strict";

  const PAGE = document.body.dataset.page || "dashboard";
  const METRIC_OPTIONS = [
    ["heart_rate", "Heart Rate (bpm)"],
    ["spo2", "SpO2 (%)"],
    ["bp_systolic", "Systolic BP (mmHg)"],
    ["bp_diastolic", "Diastolic BP (mmHg)"],
    ["temperature", "Temperature (°C)"],
    ["respiratory_rate", "Respiratory Rate (/min)"],
    ["blood_glucose", "Blood Glucose (mg/dL)"],
  ];

  // -------------------------------------------------------------------------
  // Helpers
  // -------------------------------------------------------------------------
  function esc(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function fmtTime(iso) {
    if (!iso) return "—";
    try {
      const d = new Date(iso);
      return d.toLocaleString(undefined, {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      });
    } catch {
      return iso;
    }
  }

  function getActiveActor() {
    const sel = document.getElementById("activeRoleSelect");
    return sel ? sel.value : "Nurse Liam Ortiz";
  }

  async function api(url, options = {}) {
    const opts = {
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
      ...options,
    };
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) {
      throw new Error(data.error || `Request failed (${res.status})`);
    }
    return data;
  }

  function toast(message, type = "info") {
    const container = document.getElementById("toastContainer");
    if (!container) return;
    const el = document.createElement("div");
    el.className = `toast ${type}`;
    el.textContent = message;
    container.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      setTimeout(() => el.remove(), 220);
    }, 3600);
  }

  function openModal(title, html) {
    const backdrop = document.getElementById("modalBackdrop");
    document.getElementById("modalTitle").textContent = title;
    document.getElementById("modalBody").innerHTML = html;
    backdrop.hidden = false;
  }

  function closeModal() {
    document.getElementById("modalBackdrop").hidden = true;
    document.getElementById("modalBody").innerHTML = "";
  }

  function riskMeter(score, level) {
    const pct = Math.max(5, Math.min(100, Number(score) || 0));
    const lvl = level || (pct >= 75 ? "critical" : pct >= 55 ? "high" : pct >= 35 ? "elevated" : "normal");
    return `
      <div class="risk-meter">
        <div class="risk-track"><div class="risk-fill ${esc(lvl)}" style="width:${pct}%"></div></div>
        <span class="risk-num">${pct}</span>
      </div>`;
  }

  function badge(text, cls) {
    const c = (cls || text || "low").toLowerCase().replace(/\s+/g, "_");
    return `<span class="badge badge-${esc(c)}">${esc(text)}</span>`;
  }

  function vitalsMini(v) {
    if (!v) return `<span class="muted">No readings</span>`;
    return `<span class="vitals-mini">HR ${esc(v.heart_rate)} · SpO2 ${esc(v.spo2)}% · BP ${esc(v.bp_systolic)}/${esc(v.bp_diastolic)} · T ${esc(v.temperature)}°C</span>`;
  }

  // -------------------------------------------------------------------------
  // Shell: Sidebar, Role, Mode Badge
  // -------------------------------------------------------------------------
  function initShell() {
    const sidebar = document.getElementById("sidebar");
    const backdrop = document.getElementById("sidebarBackdrop");
    const open = () => { sidebar.classList.add("open"); backdrop.classList.add("open"); };
    const close = () => { sidebar.classList.remove("open"); backdrop.classList.remove("open"); };
    document.getElementById("menuToggle")?.addEventListener("click", open);
    document.getElementById("sidebarClose")?.addEventListener("click", close);
    backdrop?.addEventListener("click", close);

    document.getElementById("modalCloseBtn")?.addEventListener("click", closeModal);
    document.getElementById("modalBackdrop")?.addEventListener("click", (e) => {
      if (e.target.id === "modalBackdrop") closeModal();
    });

    const roleSel = document.getElementById("activeRoleSelect");
    const savedRole = localStorage.getItem("careNexus_role");
    if (savedRole && roleSel) roleSel.value = savedRole;
    roleSel?.addEventListener("change", () => {
      localStorage.setItem("careNexus_role", roleSel.value);
      toast(`Active role set to ${roleSel.value}`);
    });

    refreshSystemStatus();
  }

  async function refreshSystemStatus() {
    try {
      const [sys, alertsRes] = await Promise.all([
        api("/api/system/status"),
        api("/api/alerts?status=all"),
      ]);
      const isAws = sys.mode === "aws";
      const dot = document.getElementById("sidebarModeDot");
      const title = document.getElementById("sidebarModeTitle");
      const sub = document.getElementById("sidebarModeSub");
      const pill = document.getElementById("topbarModePill");
      if (dot) dot.className = `mode-dot ${isAws ? "aws" : "local"}`;
      if (title) title.textContent = isAws ? "AWS Live Mode" : "Local Demo Mode";
      if (sub) sub.textContent = isAws ? `DynamoDB + SNS (${sys.aws_region})` : "Persistent JSON + Sim SNS";
      if (pill) {
        pill.textContent = isAws ? `AWS Connected · ${sys.aws_region}` : "Local Demo Mode (SNS Simulated)";
        pill.className = `status-pill ${isAws ? "aws" : ""}`;
      }

      const openCount = (alertsRes.alerts || []).filter((a) => a.status !== "resolved").length;
      const badgeEl = document.getElementById("navOpenAlertsCount");
      if (badgeEl) {
        badgeEl.textContent = openCount;
        badgeEl.hidden = openCount === 0;
      }
    } catch {
      /* ignore transient */
    }
  }

  // -------------------------------------------------------------------------
  // Page: Dashboard
  // -------------------------------------------------------------------------
  async function loadDashboard() {
    try {
      const data = await api("/api/dashboard/summary");
      const k = data.kpis;
      document.getElementById("kpiPatients").textContent = k.total_patients;
      document.getElementById("kpiCriticalPatients").textContent = `${k.critical_patients} critical status`;
      document.getElementById("kpiOpenAlerts").textContent = k.open_alerts;
      document.getElementById("kpiCriticalAlerts").textContent = `${k.critical_alerts} critical · ${k.resolved_alerts} resolved`;
      document.getElementById("kpiAvgRisk").textContent = k.avg_risk_score;
      document.getElementById("kpiNotifications").textContent = k.notifications_sent;
      document.getElementById("kpiActiveRules").textContent = `${k.active_rules} active trigger rules`;

      // Priority alerts
      const alertsEl = document.getElementById("priorityAlertsList");
      if (!data.priority_alerts.length) {
        alertsEl.innerHTML = `<div class="empty-state">No open trigger alerts. All patients within configured thresholds.</div>`;
      } else {
        alertsEl.innerHTML = data.priority_alerts
          .map(
            (a) => `
          <div class="alert-item sev-${esc(a.severity)}">
            <div class="alert-item-top">
              <div>
                <div class="alert-item-title">${esc(a.title)}</div>
                <div class="alert-item-meta">${esc(a.patient_name)} (${esc(a.ward)}) · ${esc(a.observed_value)} vs ${esc(a.threshold_value)} · ${fmtTime(a.created_at)}</div>
              </div>
              <div>${badge(a.severity)} ${badge(a.status)}</div>
            </div>
            <div class="alert-item-actions">
              ${a.status === "open" ? `<button class="btn btn-outline btn-xs" onclick="CN.updateAlert('${esc(a.alert_id)}','acknowledged')">Acknowledge</button>` : ""}
              ${a.status !== "escalated" ? `<button class="btn btn-warn btn-xs" onclick="CN.updateAlert('${esc(a.alert_id)}','escalated')">Escalate</button>` : ""}
              <button class="btn btn-success btn-xs" onclick="CN.updateAlert('${esc(a.alert_id)}','resolved')">Resolve</button>
            </div>
          </div>`
          )
          .join("");
      }

      // Bar charts
      renderBarChart("riskChart", [
        ["Critical", data.risk_distribution.critical, "#dc2626"],
        ["High", data.risk_distribution.high, "#ea580c"],
        ["Elevated", data.risk_distribution.elevated, "#f59e0b"],
        ["Normal", data.risk_distribution.normal, "#16a34a"],
      ]);
      renderBarChart("severityChart", [
        ["Critical", data.severity_breakdown.critical, "#dc2626"],
        ["High", data.severity_breakdown.high, "#ea580c"],
        ["Medium", data.severity_breakdown.medium, "#f59e0b"],
        ["Low", data.severity_breakdown.low, "#0284c7"],
      ]);

      // High-risk patients table
      const pBody = document.getElementById("highRiskPatientsBody");
      pBody.innerHTML = data.high_risk_patients
        .map(
          (p) => `
        <tr>
          <td><strong>${esc(p.full_name)}</strong><div class="muted mono">${esc(p.patient_id)}</div></td>
          <td>${esc(p.ward)}</td>
          <td>${riskMeter(p.risk_score, p.risk_level)}</td>
          <td>${vitalsMini(p.latest_vitals)}</td>
          <td>${badge(p.status)}</td>
        </tr>`
        )
        .join("");

      // Notifications
      const nEl = document.getElementById("recentNotificationsList");
      if (!data.recent_notifications.length) {
        nEl.innerHTML = `<div class="empty-state">No notifications dispatched yet.</div>`;
      } else {
        nEl.innerHTML = data.recent_notifications
          .map(
            (n) => `
          <div class="notif-item">
            <div class="notif-top">
              <span class="notif-subj">${esc(n.subject)}</span>
              ${badge(n.severity)}
            </div>
            <div class="notif-msg">${esc(n.channel)} · ${fmtTime(n.created_at)} · ID: <span class="mono">${esc(n.sns_message_id)}</span></div>
          </div>`
          )
          .join("");
      }
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function renderBarChart(elId, rows) {
    const el = document.getElementById(elId);
    if (!el) return;
    const max = Math.max(1, ...rows.map((r) => r[1]));
    el.innerHTML = rows
      .map(
        ([label, count, color]) => `
      <div class="bar-row">
        <div class="bar-label-row"><span>${esc(label)}</span><span>${count}</span></div>
        <div class="bar-track"><div class="bar-fill" style="width:${Math.round((count / max) * 100)}%;background:${color}"></div></div>
      </div>`
      )
      .join("");
  }

  async function initDashboard() {
    await loadDashboard();
    document.getElementById("quickSimBtn")?.addEventListener("click", async () => {
      try {
        const res = await api("/api/vitals/simulate", {
          method: "POST",
          body: JSON.stringify({ scenario: "hypoxemia" }),
        });
        toast(
          `Simulated reading for ${res.patient.full_name}: ${res.alerts_created.length} alert(s) & ${res.notifications_sent.length} SNS notification(s) fired.`,
          res.alerts_created.length ? "warn" : "info"
        );
        await Promise.all([loadDashboard(), refreshSystemStatus()]);
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  // -------------------------------------------------------------------------
  // Page: Patients
  // -------------------------------------------------------------------------
  let cachedPatients = [];

  async function loadPatients() {
    const search = document.getElementById("patientSearch")?.value.trim() || "";
    const status = document.getElementById("patientStatusFilter")?.value || "all";
    const qs = new URLSearchParams({ search, status }).toString();
    try {
      const data = await api(`/api/patients?${qs}`);
      cachedPatients = data.patients || [];
      const tbody = document.getElementById("patientsTableBody");
      if (!cachedPatients.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="muted center">No matching patients found.</td></tr>`;
        return;
      }
      tbody.innerHTML = cachedPatients
        .map(
          (p) => `
        <tr>
          <td><strong>${esc(p.full_name)}</strong><div class="muted mono">${esc(p.patient_id)} · ${esc(p.age)}y ${esc(p.gender)}</div></td>
          <td><div>${esc(p.ward)}</div><div class="muted">${esc(p.condition)}</div></td>
          <td><div>${esc(p.assigned_physician)}</div><div class="muted">${esc(p.care_coordinator)}</div></td>
          <td>${riskMeter(p.risk_score, p.risk_level)}</td>
          <td>${badge(p.status)}</td>
          <td>${vitalsMini(p.latest_vitals)}</td>
          <td class="right">
            <div class="action-group">
              <button class="btn btn-outline btn-xs" onclick="CN.viewPatient('${esc(p.patient_id)}')">View</button>
              <button class="btn btn-outline btn-xs" onclick="CN.editPatient('${esc(p.patient_id)}')">Edit</button>
              <button class="btn btn-danger btn-xs" onclick="CN.deletePatient('${esc(p.patient_id)}')">Delete</button>
            </div>
          </td>
        </tr>`
        )
        .join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function patientFormHtml(p = {}) {
    return `
      <form id="patientModalForm" class="form-grid">
        <div class="form-group span-2">
          <label>Full Name *</label>
          <input name="full_name" class="input" required value="${esc(p.full_name || "")}" />
        </div>
        <div class="form-group">
          <label>Age *</label>
          <input name="age" type="number" min="0" max="125" class="input" required value="${esc(p.age ?? 55)}" />
        </div>
        <div class="form-group">
          <label>Gender</label>
          <select name="gender" class="input">
            ${["Female", "Male", "Other"].map((g) => `<option ${p.gender === g ? "selected" : ""}>${g}</option>`).join("")}
          </select>
        </div>
        <div class="form-group">
          <label>Ward / Unit *</label>
          <input name="ward" class="input" required placeholder="e.g., ICU-2A or HomeRPM-1" value="${esc(p.ward || "")}" />
        </div>
        <div class="form-group">
          <label>Status</label>
          <select name="status" class="input">
            ${["monitoring", "stable", "critical", "discharged"].map((s) => `<option value="${s}" ${(p.status || "monitoring") === s ? "selected" : ""}>${s}</option>`).join("")}
          </select>
        </div>
        <div class="form-group span-2">
          <label>Primary Condition *</label>
          <input name="condition" class="input" required value="${esc(p.condition || "")}" />
        </div>
        <div class="form-group">
          <label>Assigned Physician</label>
          <input name="assigned_physician" class="input" value="${esc(p.assigned_physician || "Dr. Maya Patel")}" />
        </div>
        <div class="form-group">
          <label>Care Coordinator</label>
          <input name="care_coordinator" class="input" value="${esc(p.care_coordinator || "Nurse Liam Ortiz")}" />
        </div>
        <div class="form-group">
          <label>Contact Phone</label>
          <input name="contact_phone" class="input" value="${esc(p.contact_phone || "")}" />
        </div>
        <div class="form-group">
          <label>Emergency Contact</label>
          <input name="emergency_contact" class="input" value="${esc(p.emergency_contact || "")}" />
        </div>
        <div class="span-2 form-actions">
          <button type="button" class="btn btn-outline" onclick="CN.closeModal()">Cancel</button>
          <button type="submit" class="btn btn-primary">${p.patient_id ? "Save Changes" : "Enroll Patient"}</button>
        </div>
      </form>`;
  }

  function initPatients() {
    loadPatients();
    document.getElementById("patientSearch")?.addEventListener("input", loadPatients);
    document.getElementById("patientStatusFilter")?.addEventListener("change", loadPatients);
    document.getElementById("addPatientBtn")?.addEventListener("click", () => {
      openModal("Enroll New Patient", patientFormHtml());
      document.getElementById("patientModalForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const body = Object.fromEntries(new FormData(e.target).entries());
        try {
          await api("/api/patients", { method: "POST", body: JSON.stringify(body) });
          closeModal();
          toast("Patient enrolled successfully.");
          loadPatients();
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  async function viewPatient(id) {
    try {
      const data = await api(`/api/patients/${id}`);
      const p = data.patient;
      openModal(
        `${p.full_name} (${p.patient_id})`,
        `<div class="ai-result-box">
          <div class="ai-score-banner">
            <div>
              <div class="muted">AI Deterioration Risk</div>
              <div class="ai-score-big">${p.risk_score}<span style="font-size:16px;color:#64748b">/100</span></div>
            </div>
            <div>${badge(p.risk_level)} ${badge(p.status)}</div>
          </div>
          <p style="margin:0">${esc(p.ai_summary)}</p>
          <div class="diag-list">
            <div class="diag-row"><span class="diag-key">Ward / Unit</span><span>${esc(p.ward)}</span></div>
            <div class="diag-row"><span class="diag-key">Condition</span><span>${esc(p.condition)}</span></div>
            <div class="diag-row"><span class="diag-key">Care Team</span><span>${esc(p.assigned_physician)} · ${esc(p.care_coordinator)}</span></div>
            <div class="diag-row"><span class="diag-key">Latest Vitals</span><span>${vitalsMini(p.latest_vitals)}</span></div>
            <div class="diag-row"><span class="diag-key">Open Alerts</span><span>${data.alerts.filter((a) => a.status !== "resolved").length}</span></div>
          </div>
          <div class="form-actions">
            <a href="/vitals?patient_id=${encodeURIComponent(p.patient_id)}" class="btn btn-primary btn-sm">Log Vitals for Patient</a>
          </div>
        </div>`
      );
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function editPatient(id) {
    const p = cachedPatients.find((x) => x.patient_id === id);
    if (!p) return;
    openModal(`Edit Patient: ${p.full_name}`, patientFormHtml(p));
    document.getElementById("patientModalForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = Object.fromEntries(new FormData(e.target).entries());
      try {
        await api(`/api/patients/${id}`, { method: "PUT", body: JSON.stringify(body) });
        closeModal();
        toast("Patient updated.");
        loadPatients();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  async function deletePatient(id) {
    if (!confirm(`Remove patient ${id} from the roster?`)) return;
    try {
      await api(`/api/patients/${id}`, { method: "DELETE" });
      toast(`Patient ${id} removed.`);
      loadPatients();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  // -------------------------------------------------------------------------
  // Page: Vitals & AI Triage
  // -------------------------------------------------------------------------
  async function loadVitalsHistory() {
    const data = await api("/api/vitals?limit=25");
    const tbody = document.getElementById("vitalsHistoryBody");
    if (!data.vitals.length) {
      tbody.innerHTML = `<tr><td colspan="10" class="muted center">No readings recorded yet.</td></tr>`;
      return;
    }
    tbody.innerHTML = data.vitals
      .map(
        (v) => `
      <tr>
        <td class="mono">${fmtTime(v.recorded_at)}</td>
        <td><strong>${esc(v.patient_name || v.patient_id)}</strong></td>
        <td>${badge(v.source, "low")}</td>
        <td class="mono">${esc(v.heart_rate)}</td>
        <td class="mono">${esc(v.spo2)}%</td>
        <td class="mono">${esc(v.bp_systolic)}/${esc(v.bp_diastolic)}</td>
        <td class="mono">${esc(v.temperature)}°C</td>
        <td class="mono">${esc(v.respiratory_rate)}</td>
        <td class="mono">${esc(v.blood_glucose)}</td>
        <td>${riskMeter(v.ai_risk_score, v.ai_risk_level)}</td>
      </tr>`
      )
      .join("");
  }

  function renderAiResult(res) {
    const ai = res.ai_analysis;
    const panel = document.getElementById("aiResultPanel");
    panel.innerHTML = `
      <div class="ai-result-box">
        <div class="ai-score-banner">
          <div>
            <div class="muted">${esc(res.patient.full_name)} · AI Risk Score</div>
            <div class="ai-score-big">${ai.risk_score}<span style="font-size:16px;color:#64748b">/100</span></div>
          </div>
          <div style="text-align:right">
            ${badge(ai.risk_level)}
            <div class="muted" style="margin-top:4px">${ai.triggered_count} trigger rule(s) fired</div>
          </div>
        </div>
        <div>
          <strong>Clinical Summary</strong>
          <p style="margin:4px 0 0">${esc(ai.summary)}</p>
        </div>
        ${ai.flags.length ? `<div><strong>Detected Anomalies</strong><ul class="ai-list">${ai.flags.map((f) => `<li>${esc(f)}</li>`).join("")}</ul></div>` : ""}
        <div>
          <strong>AI Recommendations</strong>
          <ul class="ai-list">${ai.recommendations.map((r) => `<li>${esc(r)}</li>`).join("")}</ul>
        </div>
        ${
          res.alerts_created.length
            ? `<div><strong>Alerts &amp; SNS Notifications Dispatched</strong>
              <div class="stack-list" style="margin-top:6px">
                ${res.notifications_sent.map((n) => `<div class="notif-item"><div class="notif-top"><span class="notif-subj">${esc(n.subject)}</span>${badge(n.delivery_status)}</div><div class="notif-msg">${esc(n.channel)} · ID <span class="mono">${esc(n.sns_message_id)}</span></div></div>`).join("")}
              </div></div>`
            : `<div class="empty-state">No trigger rules breached — no SNS alert notification required.</div>`
        }
      </div>`;
  }

  async function initVitals() {
    const pRes = await api("/api/patients");
    const sel = document.getElementById("vitalPatientSelect");
    const urlPid = new URLSearchParams(window.location.search).get("patient_id");
    sel.innerHTML = pRes.patients
      .map((p) => `<option value="${esc(p.patient_id)}" ${urlPid === p.patient_id ? "selected" : ""}>${esc(p.full_name)} (${esc(p.ward)} · ${esc(p.patient_id)})</option>`)
      .join("");

    loadVitalsHistory();

    document.getElementById("vitalsForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = Object.fromEntries(new FormData(e.target).entries());
      try {
        const res = await api("/api/vitals", { method: "POST", body: JSON.stringify(body) });
        renderAiResult(res);
        toast(
          res.alerts_created.length
            ? `Saved! ${res.alerts_created.length} alert(s) triggered & SNS notified.`
            : "Vital reading saved — patient within thresholds.",
          res.alerts_created.length ? "warn" : "info"
        );
        loadVitalsHistory();
        refreshSystemStatus();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    document.querySelectorAll("[data-sim]").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const scenario = btn.dataset.sim;
        const patient_id = sel.value;
        try {
          const res = await api("/api/vitals/simulate", {
            method: "POST",
            body: JSON.stringify({ patient_id, scenario }),
          });
          renderAiResult(res);
          toast(
            `Simulated ${scenario} event for ${res.patient.full_name} (${res.alerts_created.length} alert(s)).`,
            res.alerts_created.length ? "warn" : "info"
          );
          loadVitalsHistory();
          refreshSystemStatus();
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  // -------------------------------------------------------------------------
  // Page: Alerts
  // -------------------------------------------------------------------------
  async function loadAlerts() {
    const search = document.getElementById("alertSearch")?.value.trim() || "";
    const status = document.getElementById("alertStatusFilter")?.value || "all";
    const severity = document.getElementById("alertSeverityFilter")?.value || "all";
    const qs = new URLSearchParams({ search, status, severity }).toString();
    try {
      const data = await api(`/api/alerts?${qs}`);
      const el = document.getElementById("alertsListContainer");
      if (!data.alerts.length) {
        el.innerHTML = `<div class="empty-state">No alerts match your current filters.</div>`;
        return;
      }
      el.innerHTML = data.alerts
        .map(
          (a) => `
        <div class="alert-item sev-${esc(a.severity)}">
          <div class="alert-item-top">
            <div>
              <div class="alert-item-title">${esc(a.title)} <span class="muted mono">(${esc(a.alert_id)})</span></div>
              <div class="alert-item-meta">
                <strong>${esc(a.patient_name)}</strong> (${esc(a.ward)}) · Observed: <strong>${esc(a.observed_value)}</strong> vs ${esc(a.threshold_value)} · AI Risk: ${esc(a.ai_risk_score)}/100 · ${fmtTime(a.created_at)}
              </div>
            </div>
            <div>${badge(a.severity)} ${badge(a.status)}</div>
          </div>
          <div style="font-size:13px">${esc(a.description)}</div>
          <div style="font-size:12.5px;color:#0f766e"><strong>AI Guidance:</strong> ${esc(a.ai_recommendation)}</div>
          ${a.resolution_notes ? `<div style="font-size:12px;color:#475569"><strong>Notes:</strong> ${esc(a.resolution_notes)}</div>` : ""}
          <div class="alert-item-actions">
            ${a.status === "open" ? `<button class="btn btn-outline btn-xs" onclick="CN.updateAlert('${esc(a.alert_id)}','acknowledged')">Acknowledge</button>` : ""}
            ${a.status !== "escalated" && a.status !== "resolved" ? `<button class="btn btn-warn btn-xs" onclick="CN.updateAlert('${esc(a.alert_id)}','escalated')">Escalate (SNS)</button>` : ""}
            ${a.status !== "resolved" ? `<button class="btn btn-success btn-xs" onclick="CN.resolveAlertPrompt('${esc(a.alert_id)}')">Resolve</button>` : ""}
            <button class="btn btn-outline btn-xs" style="margin-left:auto" onclick="CN.deleteAlert('${esc(a.alert_id)}')">Delete</button>
          </div>
        </div>`
        )
        .join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function updateAlert(alertId, status, notes = "") {
    try {
      await api(`/api/alerts/${alertId}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status, actor: getActiveActor(), resolution_notes: notes }),
      });
      toast(`Alert ${alertId} marked ${status}.`);
      if (PAGE === "dashboard") loadDashboard();
      if (PAGE === "alerts") loadAlerts();
      refreshSystemStatus();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function resolveAlertPrompt(alertId) {
    openModal(
      `Resolve Alert ${alertId}`,
      `<form id="resolveForm" class="form-grid">
        <div class="form-group span-2">
          <label>Clinical Resolution Notes</label>
          <textarea name="notes" class="input" rows="3" placeholder="Document bedside action, medication change, or confirmation..."></textarea>
        </div>
        <div class="span-2 form-actions">
          <button type="button" class="btn btn-outline" onclick="CN.closeModal()">Cancel</button>
          <button type="submit" class="btn btn-success">Confirm Resolution</button>
        </div>
      </form>`
    );
    document.getElementById("resolveForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const notes = new FormData(e.target).get("notes");
      closeModal();
      await updateAlert(alertId, "resolved", notes);
    });
  }

  async function deleteAlert(alertId) {
    if (!confirm(`Delete alert ${alertId}?`)) return;
    try {
      await api(`/api/alerts/${alertId}`, { method: "DELETE" });
      toast(`Alert ${alertId} deleted.`);
      loadAlerts();
      refreshSystemStatus();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function initAlerts() {
    loadAlerts();
    document.getElementById("alertSearch")?.addEventListener("input", loadAlerts);
    document.getElementById("alertStatusFilter")?.addEventListener("change", loadAlerts);
    document.getElementById("alertSeverityFilter")?.addEventListener("change", loadAlerts);
    document.getElementById("manualAlertBtn")?.addEventListener("click", async () => {
      const pRes = await api("/api/patients");
      openModal(
        "Raise Manual Patient Alert",
        `<form id="manualAlertForm" class="form-grid">
          <div class="form-group span-2">
            <label>Patient *</label>
            <select name="patient_id" class="input" required>
              ${pRes.patients.map((p) => `<option value="${esc(p.patient_id)}">${esc(p.full_name)} (${esc(p.ward)})</option>`).join("")}
            </select>
          </div>
          <div class="form-group">
            <label>Severity *</label>
            <select name="severity" class="input">
              <option value="critical">Critical</option>
              <option value="high" selected>High</option>
              <option value="medium">Medium</option>
              <option value="low">Low</option>
            </select>
          </div>
          <div class="form-group">
            <label>Observed Signal</label>
            <input name="observed_value" class="input" value="Bedside Staff Request" />
          </div>
          <div class="form-group span-2">
            <label>Alert Title *</label>
            <input name="title" class="input" required placeholder="e.g., Acute dyspnea reported" />
          </div>
          <div class="form-group span-2">
            <label>Description</label>
            <textarea name="description" class="input" rows="3" placeholder="Provide context for the care team..."></textarea>
          </div>
          <div class="span-2 form-actions">
            <button type="button" class="btn btn-outline" onclick="CN.closeModal()">Cancel</button>
            <button type="submit" class="btn btn-danger">Trigger Alert &amp; Notify SNS</button>
          </div>
        </form>`
      );
      document.getElementById("manualAlertForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const body = Object.fromEntries(new FormData(e.target).entries());
        try {
          await api("/api/alerts", { method: "POST", body: JSON.stringify(body) });
          closeModal();
          toast("Manual alert raised & SNS notification dispatched!", "warn");
          loadAlerts();
          refreshSystemStatus();
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  // -------------------------------------------------------------------------
  // Page: Rules
  // -------------------------------------------------------------------------
  let cachedRules = [];

  async function loadRules() {
    try {
      const data = await api("/api/rules");
      cachedRules = data.rules || [];
      const tbody = document.getElementById("rulesTableBody");
      if (!cachedRules.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="muted center">No trigger rules configured.</td></tr>`;
        return;
      }
      tbody.innerHTML = cachedRules
        .map(
          (r) => `
        <tr>
          <td><strong>${esc(r.name)}</strong><div class="muted" style="font-size:12px">${esc(r.ai_guidance || "")}</div></td>
          <td><code>${esc(r.patient_id)}</code></td>
          <td class="mono">${esc(r.metric)} ${esc(r.operator)} ${esc(r.threshold)}</td>
          <td>${badge(r.severity)}</td>
          <td>${esc(r.notify_channel)}</td>
          <td>${badge(r.active ? "Active" : "Paused", r.active ? "normal" : "discharged")}</td>
          <td class="right">
            <div class="action-group">
              <button class="btn btn-outline btn-xs" onclick="CN.toggleRule('${esc(r.rule_id)}', ${!r.active})">${r.active ? "Pause" : "Enable"}</button>
              <button class="btn btn-outline btn-xs" onclick="CN.editRule('${esc(r.rule_id)}')">Edit</button>
              <button class="btn btn-danger btn-xs" onclick="CN.deleteRule('${esc(r.rule_id)}')">Delete</button>
            </div>
          </td>
        </tr>`
        )
        .join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function ruleFormHtml(r = {}, patients = []) {
    return `
      <form id="ruleModalForm" class="form-grid">
        <div class="form-group span-2">
          <label>Rule Name *</label>
          <input name="name" class="input" required value="${esc(r.name || "")}" placeholder="e.g., High Fever Escalation" />
        </div>
        <div class="form-group">
          <label>Scope</label>
          <select name="patient_id" class="input">
            <option value="ALL" ${(r.patient_id || "ALL") === "ALL" ? "selected" : ""}>ALL Patients (Global)</option>
            ${patients.map((p) => `<option value="${esc(p.patient_id)}" ${r.patient_id === p.patient_id ? "selected" : ""}>${esc(p.full_name)} (${esc(p.patient_id)})</option>`).join("")}
          </select>
        </div>
        <div class="form-group">
          <label>Severity *</label>
          <select name="severity" class="input">
            ${["critical", "high", "medium", "low"].map((s) => `<option value="${s}" ${(r.severity || "high") === s ? "selected" : ""}>${s}</option>`).join("")}
          </select>
        </div>
        <div class="form-group">
          <label>Vital Metric *</label>
          <select name="metric" class="input">
            ${METRIC_OPTIONS.map(([k, lbl]) => `<option value="${k}" ${r.metric === k ? "selected" : ""}>${lbl}</option>`).join("")}
          </select>
        </div>
        <div class="form-group">
          <label>Operator *</label>
          <select name="operator" class="input">
            ${[">", ">=", "<", "<="].map((op) => `<option value="${op}" ${(r.operator || ">") === op ? "selected" : ""}>${op}</option>`).join("")}
          </select>
        </div>
        <div class="form-group">
          <label>Threshold Value *</label>
          <input name="threshold" type="number" step="0.1" class="input" required value="${esc(r.threshold ?? 100)}" />
        </div>
        <div class="form-group">
          <label>Notification Channel</label>
          <input name="notify_channel" class="input" value="${esc(r.notify_channel || "SNS + Care Team")}" />
        </div>
        <div class="form-group span-2">
          <label>AI Clinical Guidance</label>
          <textarea name="ai_guidance" class="input" rows="2">${esc(r.ai_guidance || "")}</textarea>
        </div>
        <div class="span-2 form-actions">
          <button type="button" class="btn btn-outline" onclick="CN.closeModal()">Cancel</button>
          <button type="submit" class="btn btn-primary">${r.rule_id ? "Update Rule" : "Create Rule"}</button>
        </div>
      </form>`;
  }

  async function toggleRule(id, active) {
    try {
      await api(`/api/rules/${id}`, { method: "PUT", body: JSON.stringify({ active }) });
      toast(`Rule ${active ? "enabled" : "paused"}.`);
      loadRules();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function editRule(id) {
    const r = cachedRules.find((x) => x.rule_id === id);
    if (!r) return;
    const pRes = await api("/api/patients");
    openModal(`Edit Trigger Rule`, ruleFormHtml(r, pRes.patients));
    document.getElementById("ruleModalForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = Object.fromEntries(new FormData(e.target).entries());
      body.active = r.active;
      try {
        await api(`/api/rules/${id}`, { method: "PUT", body: JSON.stringify(body) });
        closeModal();
        toast("Trigger rule updated.");
        loadRules();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  async function deleteRule(id) {
    if (!confirm(`Delete trigger rule ${id}?`)) return;
    try {
      await api(`/api/rules/${id}`, { method: "DELETE" });
      toast("Trigger rule deleted.");
      loadRules();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function initRules() {
    loadRules();
    document.getElementById("addRuleBtn")?.addEventListener("click", async () => {
      const pRes = await api("/api/patients");
      openModal("Create AI Trigger Rule", ruleFormHtml({}, pRes.patients));
      document.getElementById("ruleModalForm").addEventListener("submit", async (e) => {
        e.preventDefault();
        const body = Object.fromEntries(new FormData(e.target).entries());
        body.active = true;
        try {
          await api("/api/rules", { method: "POST", body: JSON.stringify(body) });
          closeModal();
          toast("Trigger rule created.");
          loadRules();
        } catch (err) {
          toast(err.message, "error");
        }
      });
    });
  }

  // -------------------------------------------------------------------------
  // Page: Notifications
  // -------------------------------------------------------------------------
  async function loadNotifications() {
    try {
      const [sys, nRes] = await Promise.all([
        api("/api/system/status"),
        api("/api/notifications"),
      ]);
      const diag = document.getElementById("systemDiagnostics");
      diag.innerHTML = [
        ["Runtime Mode", sys.mode === "aws" ? "AWS Live (IAM Instance Profile)" : "Local Demo Mode"],
        ["AWS Region", sys.aws_region],
        ["SNS Topic ARN", sys.sns_topic_arn],
        ["DynamoDB Patients", sys.dynamodb_tables.patients],
        ["DynamoDB Vitals", sys.dynamodb_tables.vitals],
        ["DynamoDB Alerts", sys.dynamodb_tables.alerts],
        ["DynamoDB Rules", sys.dynamodb_tables.rules],
        ["DynamoDB Notifications", sys.dynamodb_tables.notifications],
        ["Local Fallback Store", sys.local_storage_path],
      ]
        .map(([k, v]) => `<div class="diag-row"><span class="diag-key">${esc(k)}</span><span class="diag-val">${esc(v)}</span></div>`)
        .join("");

      const resetBtn = document.getElementById("resetDemoBtn");
      if (resetBtn) resetBtn.hidden = sys.mode === "aws";

      const tbody = document.getElementById("notificationsTableBody");
      if (!nRes.notifications.length) {
        tbody.innerHTML = `<tr><td colspan="7" class="muted center">No notifications logged yet.</td></tr>`;
        return;
      }
      tbody.innerHTML = nRes.notifications
        .map(
          (n) => `
        <tr>
          <td class="mono">${fmtTime(n.created_at)}</td>
          <td>${badge(n.severity)}</td>
          <td><strong>${esc(n.subject)}</strong><div class="muted" style="font-size:12px">${esc(n.message)}</div></td>
          <td>${esc(n.channel)}</td>
          <td class="mono">${esc(n.sns_message_id)}</td>
          <td>${badge(n.delivery_status)}</td>
          <td class="right"><button class="btn btn-outline btn-xs" onclick="CN.deleteNotification('${esc(n.notification_id)}')">Remove</button></td>
        </tr>`
        )
        .join("");
    } catch (err) {
      toast(err.message, "error");
    }
  }

  async function deleteNotification(id) {
    try {
      await api(`/api/notifications/${id}`, { method: "DELETE" });
      toast("Notification removed.");
      loadNotifications();
    } catch (err) {
      toast(err.message, "error");
    }
  }

  function initNotifications() {
    loadNotifications();
    document.getElementById("testNotifForm")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const body = {
        subject: document.getElementById("testNotifSubject").value,
        severity: document.getElementById("testNotifSeverity").value,
        message: document.getElementById("testNotifMessage").value,
      };
      try {
        const res = await api("/api/notifications/test", { method: "POST", body: JSON.stringify(body) });
        toast(`Dispatched via ${res.notification.channel} (${res.notification.delivery_status}).`);
        loadNotifications();
      } catch (err) {
        toast(err.message, "error");
      }
    });

    document.getElementById("resetDemoBtn")?.addEventListener("click", async () => {
      if (!confirm("Reset local demo data back to the initial clinical sample dataset?")) return;
      try {
        await api("/api/system/reset-demo", { method: "POST" });
        toast("Demo data reset successfully.");
        loadNotifications();
        refreshSystemStatus();
      } catch (err) {
        toast(err.message, "error");
      }
    });
  }

  // Expose handlers for inline onclick bindings
  window.CN = {
    closeModal,
    updateAlert,
    resolveAlertPrompt,
    deleteAlert,
    viewPatient,
    editPatient,
    deletePatient,
    toggleRule,
    editRule,
    deleteRule,
    deleteNotification,
  };

  // Boot
  document.addEventListener("DOMContentLoaded", () => {
    initShell();
    const map = {
      dashboard: initDashboard,
      patients: initPatients,
      vitals: initVitals,
      alerts: initAlerts,
      rules: initRules,
      notifications: initNotifications,
    };
    (map[PAGE] || initDashboard)();
  });
})();
