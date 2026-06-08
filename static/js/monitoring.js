/* Groundskeeper™, Admin monitoring dashboard (Step 15)
 * Vanilla JS over the DRF /api/monitoring/* endpoints. Tabbed sections, Chart.js
 * visualizations (theme-aware), and management actions: user activate/deactivate,
 * usage-alert acknowledge, feedback review/feature, waitlist mark-contacted,
 * reference-data links, and trash restore. Admin-only (server-enforced).
 */
(function () {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);
  const $$ = (sel, root) => Array.from((root || document).querySelectorAll(sel));
  const app = $("#mon-app");
  if (!app) return;
  const IS_PLATFORM = app.dataset.platformAdmin === "1";
  const API = "/api/monitoring";

  // ---- HTTP helpers -------------------------------------------------------
  function getCookie(name) {
    const m = document.cookie.match("(^|;)\\s*" + name + "\\s*=\\s*([^;]+)");
    return m ? decodeURIComponent(m.pop()) : "";
  }
  async function api(url, opts) {
    opts = opts || {};
    const headers = Object.assign(
      { "Content-Type": "application/json", "X-CSRFToken": getCookie("csrftoken") },
      opts.headers || {}
    );
    const res = await fetch(url, Object.assign({ credentials: "same-origin", headers }, opts));
    if (res.status === 204) return null;
    let body = null;
    try { body = await res.json(); } catch (e) { /* no body */ }
    if (!res.ok) {
      const err = new Error((body && (body.detail || JSON.stringify(body))) || res.statusText);
      err.status = res.status;
      throw err;
    }
    return body;
  }

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (m) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  const fmtDateTime = (s) => (s ? new Date(s).toLocaleString() : "—");
  const fmtDate = (s) => (s ? new Date(s).toLocaleDateString() : "—");
  const money = (cents) => "$" + ((cents || 0) / 100).toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const num = (n) => (n || 0).toLocaleString();

  // ---- Toasts -------------------------------------------------------------
  const toastStack = $("#toast-stack");
  function toast(msg, kind) {
    const el = document.createElement("div");
    el.className = "toast" + (kind ? " " + kind : "");
    el.innerHTML = `<span>${esc(msg)}</span>`;
    toastStack.appendChild(el);
    setTimeout(() => el.remove(), 3500);
  }

  // ---- Theme-aware chart palette -----------------------------------------
  function cssVar(name, fallback) {
    const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
    return v || fallback;
  }
  function palette() {
    const gk = cssVar("--gk", "#516838");
    return {
      fg: cssVar("--fg", "#1a1a1a"),
      muted: cssVar("--muted", "#6b7280"),
      border: cssVar("--border", "#e5e7eb"),
      gk: gk,
      series: [gk, "#4dabf7", "#ffa94d", "#f06595", "#9775fa", "#63e6be", "#ff8787", "#ffd43b"],
    };
  }
  const charts = {};
  function makeChart(id, config) {
    const el = $("#" + id);
    if (!el || typeof Chart === "undefined") return null;
    if (charts[id]) charts[id].destroy();
    const p = palette();
    Chart.defaults.color = p.muted;
    Chart.defaults.borderColor = p.border;
    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    charts[id] = new Chart(el.getContext("2d"), config);
    return charts[id];
  }

  // ---- Tabs ---------------------------------------------------------------
  const loaded = {};
  function activateTab(name) {
    $$(".mon-tab").forEach((b) => b.classList.toggle("is-active", b.dataset.tab === name));
    $$(".mon-panel").forEach((p) => p.classList.toggle("is-active", p.dataset.panel === name));
    if (!loaded[name]) {
      loaded[name] = true;
      (LOADERS[name] || (() => {}))();
    }
  }
  $("#mon-tabs").addEventListener("click", (e) => {
    const btn = e.target.closest(".mon-tab");
    if (btn) activateTab(btn.dataset.tab);
  });

  // ---- KPIs + health ------------------------------------------------------
  async function loadSummary() {
    try {
      const d = await api(`${API}/summary/`);
      $("#mon-kpis").innerHTML = [
        kpi("Tenants", num(d.tenants)),
        kpi("Users", `${num(d.active_users)}/${num(d.users)}`, "active / total"),
        kpi("Active subs", num(d.active_subscriptions)),
        kpi("MRR", money(d.mrr_cents)),
        kpi("AI requests (30d)", num(d.ai_requests_30d)),
        kpi("AI cost (30d)", money(d.ai_cost_cents_30d)),
        kpi("Pending feedback", num(d.pending_feedback)),
        kpi("Open alerts", num(d.open_usage_alerts)),
      ].join("");
      setHealthPill(d.health && d.health.overall_status);
    } catch (e) {
      $("#mon-kpis").innerHTML = `<div class="state-panel error">Couldn't load summary (${esc(e.message)}).</div>`;
    }
  }
  function kpi(label, value, sub) {
    return `<div class="kpi"><div class="kpi-val">${esc(value)}</div><div class="kpi-lbl">${esc(label)}</div>${sub ? `<div class="kpi-sub">${esc(sub)}</div>` : ""}</div>`;
  }
  function setHealthPill(status) {
    const pill = $("#mon-health-pill");
    const map = { ok: ["health-ok", "Healthy"], warn: ["health-warn", "Degraded"], down: ["health-down", "Down"] };
    const [cls, lbl] = map[status] || ["health-unknown", "Unknown"];
    pill.className = "mon-health " + cls;
    pill.querySelector(".lbl").textContent = lbl;
  }

  // ---- Overview -----------------------------------------------------------
  async function loadOverview() {
    try {
      const [subs, health, alerts] = await Promise.all([
        api(`${API}/subscriptions/`),
        api(`${API}/health/`),
        api(`${API}/usage-alerts/?unacknowledged=true`),
      ]);
      renderTierChart(subs.by_tier);
      renderHealthComponents(health.live);
      renderAlerts(alerts.results || alerts);
    } catch (e) {
      toast("Failed to load overview: " + e.message, "error");
    }
  }
  function renderTierChart(byTier) {
    const labels = Object.keys(byTier || {});
    const data = labels.map((k) => byTier[k]);
    const p = palette();
    makeChart("chart-tiers", {
      type: "doughnut",
      data: { labels, datasets: [{ data, backgroundColor: p.series, borderColor: cssVar("--card", "#fff"), borderWidth: 2 }] },
      options: { plugins: { legend: { position: "bottom" } } },
    });
  }
  function renderHealthComponents(live) {
    const el = $("#health-components");
    if (!live || !live.components) { el.innerHTML = '<li class="muted">No data.</li>'; return; }
    el.innerHTML = Object.values(live.components).map((c) =>
      `<li class="health-row state-${esc(c.status)}"><span class="dot"></span>
        <span class="hc-name">${esc(c.name)}</span>
        <span class="hc-detail muted">${esc(c.detail || "")}</span>
        <span class="hc-latency">${num(c.latency_ms)} ms</span></li>`
    ).join("");
  }
  async function renderAlerts(rows) {
    rows = rows || [];
    const el = $("#alerts-table");
    if (!rows.length) { el.innerHTML = '<p class="muted">No open alerts. 🎉</p>'; return; }
    el.innerHTML = table(
      ["Tenant", "Type", "Used/Limit", "%", "When", ""],
      rows.map((a) => [
        esc(a.organization_name), esc(a.alert_type_display),
        `${num(a.used)}/${num(a.limit)}`, `${a.percent}%`, fmtDate(a.alert_date),
        `<button class="btn-ghost btn-xs" data-ack="${a.id}">Acknowledge</button>`,
      ])
    );
    $$("[data-ack]", el).forEach((b) => b.addEventListener("click", async () => {
      try { await api(`${API}/usage-alerts/${b.dataset.ack}/acknowledge/`, { method: "POST", body: "{}" }); toast("Alert acknowledged"); loadOverview(); loadSummary(); }
      catch (e) { toast(e.message, "error"); }
    }));
  }

  // ---- Users --------------------------------------------------------------
  let userSearchTimer = null;
  async function loadUsers() {
    const q = $("#user-search").value.trim();
    const el = $("#users-table");
    try {
      const rows = await api(`${API}/users/${q ? "?q=" + encodeURIComponent(q) : ""}`);
      if (!rows.length) { el.innerHTML = '<p class="muted">No users found.</p>'; return; }
      el.innerHTML = table(
        ["Email", "Name", "Org", "Role", "Status", ""],
        rows.map((u) => [
          esc(u.email), esc(u.full_name || "—"), esc(u.organization_name || "—"),
          esc(u.role || "—"),
          u.is_active ? '<span class="pill ok">Active</span>' : '<span class="pill off">Disabled</span>',
          `<button class="btn-ghost btn-xs" data-toggle="${u.id}" data-active="${u.is_active ? 1 : 0}">${u.is_active ? "Deactivate" : "Activate"}</button>`,
        ])
      );
      $$("[data-toggle]", el).forEach((b) => b.addEventListener("click", async () => {
        try {
          await api(`${API}/users/${b.dataset.toggle}/`, { method: "PATCH", body: JSON.stringify({ is_active: b.dataset.active !== "1" }) });
          toast("User updated"); loadUsers();
        } catch (e) { toast(e.message, "error"); }
      }));
    } catch (e) { el.innerHTML = `<div class="state-panel error">${esc(e.message)}</div>`; }
  }
  $("#user-search").addEventListener("input", () => {
    clearTimeout(userSearchTimer);
    userSearchTimer = setTimeout(loadUsers, 300);
  });

  // ---- AI usage -----------------------------------------------------------
  async function loadAI() {
    try {
      const d = await api(`${API}/ai-usage/?days=30`);
      renderAITimeseries(d.timeseries);
      renderAICost(d.by_tenant);
      renderAITable(d.by_tenant);
    } catch (e) { toast("Failed to load AI usage: " + e.message, "error"); }
  }
  function renderAITimeseries(series) {
    series = series || [];
    const p = palette();
    makeChart("chart-ai-timeseries", {
      type: "line",
      data: {
        labels: series.map((s) => s.date.slice(5)),
        datasets: [
          { label: "Requests", data: series.map((s) => s.requests), borderColor: p.gk, backgroundColor: "transparent", tension: 0.3, yAxisID: "y" },
          { label: "Cost ($)", data: series.map((s) => (s.cost_cents || 0) / 100), borderColor: p.series[1], backgroundColor: "transparent", tension: 0.3, yAxisID: "y1" },
        ],
      },
      options: {
        interaction: { mode: "index", intersect: false },
        scales: { y: { position: "left", beginAtZero: true }, y1: { position: "right", beginAtZero: true, grid: { drawOnChartArea: false } } },
        plugins: { legend: { position: "bottom" } },
      },
    });
  }
  function renderAICost(byTenant) {
    const top = (byTenant || []).slice(0, 8);
    const p = palette();
    makeChart("chart-ai-cost", {
      type: "bar",
      data: { labels: top.map((t) => t.organization_name), datasets: [{ label: "Cost ($)", data: top.map((t) => (t.cost_cents || 0) / 100), backgroundColor: p.gk }] },
      options: { indexAxis: "y", plugins: { legend: { display: false } }, scales: { x: { beginAtZero: true } } },
    });
  }
  function renderAITable(byTenant) {
    const el = $("#ai-table");
    byTenant = byTenant || [];
    if (!byTenant.length) { el.innerHTML = '<p class="muted">No AI usage recorded.</p>'; return; }
    el.innerHTML = table(
      ["Tenant", "Plan", "Requests", "Tokens", "Errors", "Est. cost"],
      byTenant.map((t) => [
        esc(t.organization_name), esc(t.plan_tier || "—"), num(t.requests),
        num(t.tokens), num(t.errors), money(t.cost_cents),
      ])
    );
  }

  // ---- Subscriptions ------------------------------------------------------
  async function loadSubs() {
    try {
      const d = await api(`${API}/subscriptions/`);
      renderSubStatus(d.by_status);
      renderChurn(d.churn_series);
      renderSubEvents(d.recent_events);
    } catch (e) { toast("Failed to load subscriptions: " + e.message, "error"); }
  }
  function renderSubStatus(byStatus) {
    const labels = Object.keys(byStatus || {});
    const p = palette();
    makeChart("chart-sub-status", {
      type: "pie",
      data: { labels, datasets: [{ data: labels.map((k) => byStatus[k]), backgroundColor: p.series, borderColor: cssVar("--card", "#fff"), borderWidth: 2 }] },
      options: { plugins: { legend: { position: "bottom" } } },
    });
  }
  function renderChurn(series) {
    series = series || [];
    const p = palette();
    makeChart("chart-churn", {
      type: "bar",
      data: {
        labels: series.map((s) => s.week.slice(5)),
        datasets: [
          { label: "Churned", data: series.map((s) => s.churned), backgroundColor: p.series[3] },
          { label: "Events", data: series.map((s) => s.events), backgroundColor: p.border },
        ],
      },
      options: { plugins: { legend: { position: "bottom" } }, scales: { y: { beginAtZero: true } } },
    });
  }
  function renderSubEvents(events) {
    const el = $("#sub-events-table");
    events = events || [];
    if (!events.length) { el.innerHTML = '<p class="muted">No subscription events yet.</p>'; return; }
    el.innerHTML = table(
      ["Tenant", "Transition", "Source", "Churn", "When"],
      events.map((ev) => [
        esc(ev.organization_name),
        `${esc(ev.old_status || "∅")} → ${esc(ev.new_status || "∅")}`,
        esc(ev.source), ev.is_churn ? '<span class="pill off">Churn</span>' : "—",
        fmtDateTime(ev.created_at),
      ])
    );
  }

  // ---- Feedback -----------------------------------------------------------
  async function loadFeedback() {
    const status = $("#feedback-filter").value;
    const el = $("#feedback-list");
    el.innerHTML = '<div class="spinner"></div>';
    try {
      const rows = await api(`${API}/feedback/${status ? "?status=" + status : ""}`);
      const list = rows.results || rows;
      if (!list.length) { el.innerHTML = '<p class="muted">No feedback in this view.</p>'; return; }
      el.innerHTML = list.map((f) => `
        <div class="feedback-item" data-id="${f.id}">
          <div class="fb-head">
            <span class="fb-stars">${"★".repeat(f.rating)}${"☆".repeat(5 - f.rating)}</span>
            <strong>${esc(f.title)}</strong>
            <span class="pill ${f.status}">${esc(f.status)}</span>
            ${f.is_featured ? '<span class="pill ok">Featured</span>' : ""}
          </div>
          <p class="fb-body">${esc(f.body)}</p>
          <div class="fb-meta muted">${esc(f.author)} · ${esc(f.organization_name || "")} · ${fmtDate(f.created_at)}</div>
          <div class="fb-actions">
            <button class="btn-ghost btn-xs" data-review="approved">Approve</button>
            <button class="btn-ghost btn-xs" data-review="rejected">Reject</button>
            <button class="btn-ghost btn-xs" data-feature>${f.is_featured ? "Unfeature" : "Feature"}</button>
          </div>
        </div>`).join("");
      $$(".feedback-item", el).forEach((item) => {
        const id = item.dataset.id;
        $$("[data-review]", item).forEach((b) => b.addEventListener("click", async () => {
          try { await api(`${API}/feedback/${id}/review/`, { method: "POST", body: JSON.stringify({ status: b.dataset.review }) }); toast("Feedback " + b.dataset.review); loadFeedback(); loadSummary(); }
          catch (e) { toast(e.message, "error"); }
        }));
        const fb = $("[data-feature]", item);
        if (fb) fb.addEventListener("click", async () => {
          try { await api(`${API}/feedback/${id}/feature/`, { method: "POST", body: "{}" }); loadFeedback(); }
          catch (e) { toast(e.message, "error"); }
        });
      });
    } catch (e) { el.innerHTML = `<div class="state-panel error">${esc(e.message)}</div>`; }
  }
  $("#feedback-filter").addEventListener("change", loadFeedback);

  // ---- Waitlist -----------------------------------------------------------
  async function loadWaitlist() {
    const el = $("#waitlist-table");
    try {
      const rows = await api(`${API}/waitlist/`);
      if (!rows.length) { el.innerHTML = '<p class="muted">No waitlist entries.</p>'; return; }
      el.innerHTML = table(
        ["Email", "Org", "Plan", "Interval", "Contacted", ""],
        rows.map((w) => [
          esc(w.email), esc(w.organization_name || "—"), esc(w.requested_plan || "any"),
          esc(w.billing_interval), w.contacted ? '<span class="pill ok">Yes</span>' : '<span class="pill off">No</span>',
          `<button class="btn-ghost btn-xs" data-contact="${w.id}" data-val="${w.contacted ? 0 : 1}">${w.contacted ? "Mark open" : "Mark contacted"}</button>`,
        ])
      );
      $$("[data-contact]", el).forEach((b) => b.addEventListener("click", async () => {
        try { await api(`${API}/waitlist/${b.dataset.contact}/contacted/`, { method: "POST", body: JSON.stringify({ contacted: b.dataset.val === "1" }) }); toast("Waitlist updated"); loadWaitlist(); }
        catch (e) { toast(e.message, "error"); }
      }));
    } catch (e) { el.innerHTML = `<div class="state-panel error">${esc(e.message)}</div>`; }
  }

  // ---- Reference data -----------------------------------------------------
  const REF_LINKS = [
    ["Roles", "/api/reference/roles/"],
    ["Permissions", "/api/reference/permissions/"],
    ["Work order statuses", "/api/reference/work-order-statuses/"],
    ["Work order priorities", "/api/reference/work-order-priorities/"],
    ["Work order categories", "/api/reference/work-order-categories/"],
    ["Expense categories", "/api/reference/expense-categories/"],
    ["Invoice statuses", "/api/reference/invoice-statuses/"],
    ["Media kinds", "/api/reference/media-kinds/"],
    ["Media tags", "/api/reference/media-tags/"],
    ["Approval statuses", "/api/reference/approval-statuses/"],
    ["Mileage rates", "/api/reference/mileage-rates/"],
  ];
  function loadReference() {
    $("#ref-links").innerHTML = REF_LINKS.map(([name, url]) =>
      `<li><a class="ref-link" href="${url}" target="_blank" rel="noopener"><span>${esc(name)}</span><span class="muted">${esc(url)}</span></a></li>`
    ).join("");
  }

  // ---- Trash --------------------------------------------------------------
  async function loadTrash() {
    const el = $("#trash-table");
    try {
      const rows = await api(`${API}/trash/`);
      if (!rows.length) { el.innerHTML = '<p class="muted">Trash is empty.</p>'; return; }
      el.innerHTML = table(
        ["Type", "Record", "Deleted", ""],
        rows.map((r) => [
          esc(r.model_label), esc(r.label), fmtDateTime(r.deleted_at),
          `<button class="btn-ghost btn-xs" data-restore-model="${esc(r.model)}" data-restore-id="${r.id}">Restore</button>`,
        ])
      );
      $$("[data-restore-id]", el).forEach((b) => b.addEventListener("click", async () => {
        try { await api(`${API}/trash/`, { method: "POST", body: JSON.stringify({ model: b.dataset.restoreModel, id: b.dataset.restoreId }) }); toast("Record restored"); loadTrash(); }
        catch (e) { toast(e.message, "error"); }
      }));
    } catch (e) { el.innerHTML = `<div class="state-panel error">${esc(e.message)}</div>`; }
  }

  // ---- Small table helper -------------------------------------------------
  function table(headers, rows) {
    return `<table class="mon-table"><thead><tr>${headers.map((h) => `<th>${esc(h)}</th>`).join("")}</tr></thead>
      <tbody>${rows.map((r) => `<tr>${r.map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`;
  }

  const LOADERS = {
    overview: loadOverview,
    users: loadUsers,
    ai: loadAI,
    subs: loadSubs,
    feedback: loadFeedback,
    waitlist: loadWaitlist,
    reference: loadReference,
    trash: loadTrash,
  };

  // Re-theme charts on theme toggle.
  document.addEventListener("themechange", () => {
    Object.keys(loaded).forEach((name) => { if (loaded[name] && LOADERS[name]) LOADERS[name](); });
  });

  // Init.
  loadSummary();
  loaded.overview = true;
  loadOverview();
})();
