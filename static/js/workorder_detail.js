/* Groundskeeper™, Work Order detail + realtime thread (Step 8)
 * Loads a single work order over the DRF API and opens a Channels WebSocket
 * (/ws/workorders/<id>/) for the live comment thread, presence, typing
 * indicators, status pushes, and approval updates.
 */
(function () {
  "use strict";

  const root = document.getElementById("wo-detail");
  const WO_ID = root.dataset.woId;
  const CAN_MANAGE = root.dataset.canManage === "1";
  const CAN_APPROVE = root.dataset.canApprove === "1";
  const $ = (sel) => document.querySelector(sel);

  function getCookie(name) {
    const m = document.cookie.match("(^|;)\\s*" + name + "\\s*=\\s*([^;]+)");
    return m ? decodeURIComponent(m.pop()) : "";
  }
  function csrfHeaders(extra) {
    return Object.assign(
      { "X-CSRFToken": getCookie("csrftoken"), "Content-Type": "application/json" },
      extra || {}
    );
  }
  async function api(url, opts) {
    const res = await fetch(url, Object.assign({ credentials: "same-origin" }, opts));
    if (res.status === 204) return null;
    let body = null;
    try { body = await res.json(); } catch (e) {}
    if (!res.ok) {
      const err = new Error((body && (body.detail || JSON.stringify(body))) || res.statusText);
      err.status = res.status; err.body = body;
      throw err;
    }
    return body;
  }

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (m) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  const money = (c) => (c == null ? "$0.00" : "$" + (c / 100).toLocaleString(undefined, { minimumFractionDigits: 2 }));
  const fmtDateTime = (s) => (s ? new Date(s).toLocaleString() : "");
  const fmtTime = (s) => (s ? new Date(s).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "");

  function chip(detail) {
    if (!detail) return "";
    return `<span class="wo-chip" style="--chip:${esc(detail.color || "var(--muted)")}">${esc(detail.name)}</span>`;
  }

  // ---- Toasts -------------------------------------------------------------
  function toast(msg, kind) {
    const stack = $("#toasts");
    const el = document.createElement("div");
    el.className = "toast " + (kind || "");
    el.textContent = msg;
    stack.appendChild(el);
    setTimeout(() => el.remove(), 3500);
  }

  // ---- State --------------------------------------------------------------
  let WO = null;
  let ME = null;
  let STATUSES = [];
  const presence = new Map(); // user_id -> name

  // ---- Render -------------------------------------------------------------
  function renderWorkOrder() {
    $("#wo-number").textContent = WO.number || "Work order";
    $("#wo-title").textContent = WO.title;
    $("#wo-property").textContent = WO.property_label
      ? (WO.property_label + (WO.unit_label ? " · Unit " + WO.unit_label : ""))
      : "";
    $("#wo-description").textContent = WO.description || "No description provided.";

    $("#wo-chips").innerHTML = [
      chip(WO.status_detail), chip(WO.priority_detail), chip(WO.category_detail),
    ].join("");

    const facts = [
      ["Requested by", WO.requested_by_name],
      ["Assignee", WO.assignee_name],
      ["Vendor", WO.vendor_name],
      ["Due", fmtDateTime(WO.due_at)],
      ["Scheduled", fmtDateTime(WO.scheduled_for)],
      ["Started", fmtDateTime(WO.started_at)],
      ["Completed", fmtDateTime(WO.completed_at)],
      ["Source", WO.source],
    ].filter((f) => f[1]);
    $("#wo-facts").innerHTML = facts.map((f) => `<dt>${esc(f[0])}</dt><dd>${esc(f[1])}</dd>`).join("");

    // Status select (inside data-manage-section; absent for non-managers)
    const statusSelect = $("#status-select");
    if (statusSelect && STATUSES.length) {
      statusSelect.innerHTML = STATUSES.map((s) =>
        `<option value="${s.id}" ${s.id === WO.status ? "selected" : ""}>${esc(s.name)}</option>`).join("");
    }

    // Approval (inside data-manage-section; absent for non-managers)
    const approvalLabel = $("#wo-approval-label");
    if (approvalLabel) {
      const ap = WO.approval_detail;
      approvalLabel.innerHTML = ap
        ? ("Approval: " + chip(ap) + (WO.approved_by_name ? " by " + esc(WO.approved_by_name) : ""))
        : "Approval: pending review";
    }
    const apActions = $("#approval-actions");
    if (CAN_APPROVE && apActions) apActions.hidden = false;
  }

  function renderLines() {
    Promise.all([
      api(`/api/labor-lines/?work_order=${WO_ID}`),
      api(`/api/material-lines/?work_order=${WO_ID}`),
    ]).then(([labor, materials]) => {
      const lab = labor.results || labor;
      const mat = materials.results || materials;
      const rows = [];
      lab.forEach((l) => rows.push(`<tr><td>Labor</td><td>${esc(l.description || l.worker_name || "—")}</td><td>${esc(l.hours)}h × ${money(l.rate_cents)}</td><td>${money(l.line_total_cents)}</td></tr>`));
      mat.forEach((m) => rows.push(`<tr><td>Material</td><td>${esc(m.description)}</td><td>${esc(m.quantity)} × ${money(m.unit_cost_cents)}</td><td>${money(m.line_total_cents)}</td></tr>`));
      $("#wo-lines").innerHTML = rows.length
        ? `<table class="data-table"><thead><tr><th>Type</th><th>Item</th><th>Calc</th><th>Total</th></tr></thead><tbody>${rows.join("")}</tbody></table>`
        : '<p class="muted">No labor or materials recorded.</p>';
      $("#wo-total").innerHTML = `Labor ${money(WO.labor_total_cents)} · Materials ${money(WO.material_total_cents)} · <strong>Total ${money(WO.total_cost_cents)}</strong>`;
    }).catch(() => {});
  }

  function renderMedia() {
    api(`/api/work-orders/${WO_ID}/media/`).then((items) => {
      const grid = $("#wo-media");
      if (!items.length) { grid.innerHTML = '<p class="muted">No before/after media yet.</p>'; return; }
      grid.innerHTML = items.map((m) => `
        <figure class="wo-media-item">
          <span class="wo-media-phase phase-${esc(m.phase)}">${esc(m.phase)}</span>
          ${m.url ? `<a href="${esc(m.url)}" target="_blank" rel="noopener"><img src="${esc(m.url)}" alt="${esc(m.caption || m.phase)}" loading="lazy" onerror="this.replaceWith(document.createTextNode('🔗 ' + (this.alt||'media')))" /></a>` : "External media is unavailable offline."}
          ${m.caption ? `<figcaption>${esc(m.caption)}</figcaption>` : ""}
        </figure>`).join("");
    }).catch(() => {});
  }

  // ---- Comments -----------------------------------------------------------
  const seenComments = new Set();
  function addComment(c, scroll) {
    if (c.id && seenComments.has(c.id)) return;
    if (c.id) seenComments.add(c.id);
    const box = $("#wo-messages");
    const mine = ME && c.author === ME.id;
    const el = document.createElement("div");
    el.className = "wo-msg" + (c.is_system ? " system" : "") + (mine ? " mine" : "");
    if (c.is_system) {
      el.innerHTML = `<span class="wo-msg-sys">${esc(c.body)}</span><time>${fmtTime(c.created_at)}</time>`;
    } else {
      el.innerHTML = `<div class="wo-msg-meta"><strong>${esc(c.author_name || "Someone")}</strong><time>${fmtTime(c.created_at)}</time></div><div class="wo-msg-body">${esc(c.body)}</div>`;
    }
    box.appendChild(el);
    if (scroll !== false) box.scrollTop = box.scrollHeight;
  }

  function loadComments() {
    api(`/api/work-orders/${WO_ID}/comments/`).then((items) => {
      $("#wo-messages").innerHTML = "";
      seenComments.clear();
      items.forEach((c) => addComment(c, false));
      $("#wo-messages").scrollTop = $("#wo-messages").scrollHeight;
    }).catch(() => {});
  }

  // ---- Presence -----------------------------------------------------------
  function renderPresence() {
    const box = $("#wo-presence");
    const names = Array.from(presence.values());
    if (!names.length) { box.innerHTML = ""; return; }
    box.innerHTML = names.slice(0, 6).map((n) =>
      `<span class="wo-avatar" title="${esc(n)}">${esc((n || "?").charAt(0).toUpperCase())}</span>`).join("") +
      `<span class="wo-presence-count">${names.length} viewing</span>`;
  }

  // ---- WebSocket ----------------------------------------------------------
  let ws = null;
  let typingTimer = null;
  const typingUsers = new Map();

  function setConn(state) {
    const el = $("#wo-conn");
    el.className = "wo-conn " + state;
    el.title = state === "live" ? "Live" : state === "connecting" ? "Connecting…" : "Offline";
  }

  function connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    setConn("connecting");
    ws = new WebSocket(`${proto}://${location.host}/ws/workorders/${WO_ID}/`);
    ws.onopen = () => {
      setConn("live");
      ws.send(JSON.stringify({ action: "presence_ping" }));
    };
    ws.onclose = () => { setConn("off"); setTimeout(connect, 3000); };
    ws.onerror = () => setConn("off");
    ws.onmessage = (evt) => {
      let msg; try { msg = JSON.parse(evt.data); } catch (e) { return; }
      const p = msg.payload || {};
      switch (msg.type) {
        case "comment": addComment(p, true); break;
        case "status": if (p.status) refreshHeader(); break;
        case "updated": refreshHeader(); renderLines(); break;
        case "media": renderMedia(); break;
        case "presence": handlePresence(p); break;
        case "typing": handleTyping(p); break;
      }
    };
  }

  function handlePresence(p) {
    if (p.event === "leave") {
      presence.delete(p.user_id);
    } else { // join / here
      presence.set(p.user_id, p.name);
      // When a new peer joins, re-announce so they see us too.
      if (p.event === "join" && ws && ws.readyState === 1 && ME && p.user_id !== ME.id) {
        ws.send(JSON.stringify({ action: "presence_ping" }));
      }
    }
    renderPresence();
  }

  function handleTyping(p) {
    if (p.is_typing) {
      typingUsers.set(p.user_id, p.name);
    } else {
      typingUsers.delete(p.user_id);
    }
    const names = Array.from(typingUsers.values());
    $("#wo-typing").textContent = names.length
      ? (names.join(", ") + (names.length === 1 ? " is typing…" : " are typing…"))
      : "";
    // auto-clear stale indicators
    clearTimeout(handleTyping._t);
    handleTyping._t = setTimeout(() => { typingUsers.clear(); $("#wo-typing").textContent = ""; }, 4000);
  }

  function refreshHeader() {
    api(`/api/work-orders/${WO_ID}/`).then((data) => { WO = data; renderWorkOrder(); }).catch(() => {});
  }

  // ---- Actions ------------------------------------------------------------
  $("#comment-form").onsubmit = async (e) => {
    e.preventDefault();
    const ta = $("#comment-body");
    const body = ta.value.trim();
    if (!body) return;
    ta.value = "";
    try {
      await api(`/api/work-orders/${WO_ID}/add-comment/`, {
        method: "POST", headers: csrfHeaders(), body: JSON.stringify({ body }),
      });
      // Broadcast delivers our own message back; nothing else to do.
    } catch (err) { toast(err.message || "Could not send.", "error"); ta.value = body; }
  };

  $("#comment-body").addEventListener("input", () => {
    if (ws && ws.readyState === 1) {
      ws.send(JSON.stringify({ action: "typing", is_typing: true }));
      clearTimeout(typingTimer);
      typingTimer = setTimeout(() => {
        if (ws && ws.readyState === 1) ws.send(JSON.stringify({ action: "typing", is_typing: false }));
      }, 1500);
    }
  });

  if (CAN_MANAGE) {
    $("#status-select").onchange = async (e) => {
      try {
        WO = await api(`/api/work-orders/${WO_ID}/set-status/`, {
          method: "POST", headers: csrfHeaders(), body: JSON.stringify({ status: Number(e.target.value) }),
        });
        renderWorkOrder();
        toast("Status updated", "ok");
      } catch (err) { toast(err.message || "Update failed.", "error"); }
    };
    $("#media-form").onsubmit = async (e) => {
      e.preventDefault();
      const form = new FormData();
      const file = $("#media-file").files[0];
      const url = $("#media-url").value.trim();
      if (!file && !url) { toast("Choose a file or enter a URL.", "error"); return; }
      if (file) form.append("file", file);
      if (url) form.append("external_url", url);
      form.append("work_order", WO_ID);
      form.append("phase", $("#media-phase").value);
      form.append("caption", $("#media-caption").value);
      try {
        await api("/api/work-order-media/", { method: "POST", headers: { "X-CSRFToken": getCookie("csrftoken") }, body: form });
        e.target.reset();
        renderMedia();
        toast("Media added", "ok");
      } catch (err) { toast(err.message || "Upload failed.", "error"); }
    };
  } else {
    document.querySelectorAll("[data-manage-section]").forEach((el) => el.remove());
  }

  if (CAN_APPROVE) {
    $("#btn-approve").onclick = () => decide("approve");
    $("#btn-reject").onclick = () => decide("reject");
  }
  async function decide(kind) {
    try {
      WO = await api(`/api/work-orders/${WO_ID}/${kind}/`, { method: "POST", headers: csrfHeaders() });
      renderWorkOrder();
      toast("Work order " + (kind === "approve" ? "approved" : "rejected"), "ok");
    } catch (err) { toast(err.message || "Action failed.", "error"); }
  }

  // ---- Init ---------------------------------------------------------------
  async function init() {
    $("#wo-error").hidden = true;
    $("#wo-loading").hidden = false;
    try {
      [ME, STATUSES, WO] = await Promise.all([
        api("/api/auth/me/"),
        api("/api/reference/work-order-statuses/?ordering=sort_order").then((d) => d.results || d),
        api(`/api/work-orders/${WO_ID}/`),
      ]);
      $("#wo-loading").hidden = true;
      $("#wo-body").hidden = false;
      renderWorkOrder();
      renderLines();
      renderMedia();
      loadComments();
      connect();
    } catch (err) {
      $("#wo-loading").hidden = true;
      $("#wo-error").hidden = false;
      $("#wo-error-msg").textContent = err.status === 404
        ? "Work order not found."
        : (err.message || "Could not load this work order.");
    }
  }
  $("#wo-retry").onclick = init;
  init();
})();
