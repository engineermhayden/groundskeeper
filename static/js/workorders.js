/* Groundskeeper™, Work Orders list UI (Step 8)
 * Vanilla JS client over the DRF /api/ work-order endpoints.
 * Tabs (work orders / recurring schedules), search + filters,
 * loading/empty/error states, create/edit modals, soft delete + undo.
 */
(function () {
  "use strict";

  const CAN_MANAGE = !!window.GK_CAN_MANAGE;
  const CAN_CREATE = CAN_MANAGE || !!window.GK_CAN_CREATE;
  const USER_ID = window.GK_USER_ID == null ? null : Number(window.GK_USER_ID);
  const $ = (sel, root) => (root || document).querySelector(sel);

  // A creator (without manage rights) may edit/delete only the work orders
  // they raised, and may never assign an owner/vendor. Managers can do all.
  function canEditRow(res, r) {
    if (CAN_MANAGE) return true;
    if (res.endpoint === "/api/work-orders/" && CAN_CREATE && !r.is_deleted) {
      return USER_ID != null && Number(r.requested_by) === USER_ID;
    }
    return false;
  }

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
    try { body = await res.json(); } catch (e) { /* no body */ }
    if (!res.ok) {
      const err = new Error((body && (body.detail || JSON.stringify(body))) || res.statusText);
      err.status = res.status; err.body = body;
      throw err;
    }
    return body;
  }

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (m) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  const money = (c) => (c == null ? "" : "$" + (c / 100).toLocaleString(undefined, { minimumFractionDigits: 2 }));
  const fmtDate = (s) => (s ? new Date(s).toLocaleDateString() : "");

  function chip(detail) {
    if (!detail) return "";
    const color = detail.color || "var(--muted)";
    return `<span class="wo-chip" style="--chip:${esc(color)}">${esc(detail.name)}</span>`;
  }

  // ---- Reference + FK caches ----------------------------------------------
  let REF = { status: [], priority: [], category: [] };
  let PROPERTIES = [];
  let UNITS = [];

  async function loadRefs() {
    const [st, pr, cat] = await Promise.all([
      api("/api/reference/work-order-statuses/?ordering=sort_order"),
      api("/api/reference/work-order-priorities/?ordering=sort_order"),
      api("/api/reference/work-order-categories/?ordering=sort_order"),
    ]);
    REF.status = (st.results || st);
    REF.priority = (pr.results || pr);
    REF.category = (cat.results || cat);
    fillFilter($("#filter-status"), REF.status, "All statuses");
    fillFilter($("#filter-priority"), REF.priority, "All priorities");
  }
  function fillFilter(sel, items, blank) {
    sel.innerHTML = `<option value="">${blank}</option>` +
      items.map((i) => `<option value="${i.id}">${esc(i.name)}</option>`).join("");
  }
  async function loadProps() {
    const data = await api("/api/properties/?ordering=property_number&page_size=200");
    PROPERTIES = data.results || data;
  }
  async function loadUnits() {
    const data = await api("/api/units/?ordering=unit_number&page_size=500");
    UNITS = data.results || data;
  }

  // ---- Resource definitions -----------------------------------------------
  const RESOURCES = {
    "work-orders": {
      label: "Work order", endpoint: "/api/work-orders/",
      columns: [
        { key: "number", title: "#", render: (r) => `<a class="wo-link" href="/app/work-orders/${r.id}/">${esc(r.number || "—")}</a>` },
        { key: "title", title: "Title", render: (r) => `<a class="wo-link" href="/app/work-orders/${r.id}/">${esc(r.title)}</a>` },
        { key: "property_label", title: "Property" },
        { key: "status", title: "Status", render: (r) => chip(r.status_detail) },
        { key: "priority", title: "Priority", render: (r) => chip(r.priority_detail) },
        { key: "assignee_name", title: "Assignee", render: (r) => esc(r.assignee_name || "—") },
        { key: "due_at", title: "Due", render: (r) => fmtDate(r.due_at) },
        { key: "total_cost_cents", title: "Cost", render: (r) => money(r.total_cost_cents) },
      ],
      fields: () => {
        const base = [
          { name: "title", label: "Title *", required: true },
          { name: "property", label: "Property *", type: "fk", source: "properties", required: true },
          { name: "unit", label: "Unit (optional)", type: "fk", source: "units", allowBlank: true },
          { name: "status", label: "Status", type: "ref", source: "status", half: true },
          { name: "priority", label: "Priority", type: "ref", source: "priority", half: true },
          { name: "category", label: "Category", type: "ref", source: "category", allowBlank: true, half: true },
        ];
        // Assignment is management-only; creators raise unassigned work.
        const assignment = CAN_MANAGE ? [
          { name: "assignee", label: "Assignee", type: "user", allowBlank: true, half: true },
          { name: "vendor", label: "Vendor", type: "user", allowBlank: true, half: true },
        ] : [];
        const rest = [
          { name: "due_at", label: "Due", type: "datetime-local", half: true },
          { name: "scheduled_for", label: "Scheduled for", type: "datetime-local", half: true },
          { name: "estimated_cost_cents", label: "Estimated cost (cents)", type: "number", half: true },
          { name: "description", label: "Description", type: "textarea" },
        ];
        return [...base, ...assignment, ...rest];
      },
    },
    "schedules": {
      label: "Recurring schedule", endpoint: "/api/maintenance-schedules/",
      columns: [
        { key: "name", title: "Name" },
        { key: "property_label", title: "Property" },
        { key: "frequency", title: "Frequency", render: (r) => `${esc(r.frequency)} ×${r.interval}` },
        { key: "next_run_at", title: "Next run", render: (r) => fmtDate(r.next_run_at) },
        { key: "generated_count", title: "Generated" },
        { key: "is_active", title: "Active", render: (r) => r.is_active ? '<span class="wo-chip" style="--chip:#10b981">Active</span>' : '<span class="wo-chip" style="--chip:#9ca3af">Paused</span>' },
      ],
      fields: () => [
        { name: "name", label: "Name *", required: true },
        { name: "property", label: "Property *", type: "fk", source: "properties", required: true },
        { name: "unit", label: "Unit (optional)", type: "fk", source: "units", allowBlank: true },
        { name: "category", label: "Category", type: "ref", source: "category", allowBlank: true, half: true },
        { name: "priority", label: "Priority", type: "ref", source: "priority", allowBlank: true, half: true },
        { name: "frequency", label: "Frequency", type: "select", options: ["daily", "weekly", "monthly", "quarterly", "yearly"], half: true },
        { name: "interval", label: "Every N", type: "number", default: 1, half: true },
        { name: "lead_time_days", label: "Lead time (days)", type: "number", default: 0, half: true },
        { name: "start_on", label: "Start on", type: "date", half: true },
        { name: "is_active", label: "Active", type: "checkbox", default: true },
        { name: "description", label: "Description", type: "textarea" },
      ],
      rowActions: (r) => CAN_MANAGE ? `<button type="button" class="btn-ghost btn-xs" data-run="${r.id}">Run now</button>` : "",
    },
  };

  let USERS = [];
  async function loadUsers() {
    try {
      const data = await api("/api/auth/org-users/");
      USERS = data.results || data || [];
    } catch (e) { USERS = []; }
  }

  // ---- State --------------------------------------------------------------
  let currentTab = "work-orders";
  const panel = $("#panel");

  function setState(html) { panel.innerHTML = html; }
  function loading() { setState('<div class="state-panel"><div class="spinner"></div><p>Loading…</p></div>'); }
  function emptyState(msg) { setState(`<div class="state-panel"><p>${esc(msg)}</p></div>`); }
  function errorState(msg, retry) {
    setState(`<div class="state-panel error"><p>${esc(msg)}</p><button class="btn-ghost" id="retry">Retry</button></div>`);
    const r = $("#retry"); if (r) r.onclick = retry;
  }

  function buildQuery() {
    const params = new URLSearchParams();
    const q = $("#search").value.trim();
    if (q) params.set("search", q);
    if (currentTab === "work-orders") {
      const st = $("#filter-status").value, pr = $("#filter-priority").value;
      if (st) params.set("status", st);
      if (pr) params.set("priority", pr);
    }
    if ($("#show-trash").checked) params.set("include_deleted", "true");
    params.set("ordering", currentTab === "schedules" ? "next_run_at" : "-created_at");
    return params.toString();
  }

  async function loadList() {
    const res = RESOURCES[currentTab];
    loading();
    try {
      const data = await api(res.endpoint + "?" + buildQuery());
      const rows = data.results || data;
      if (!rows.length) { emptyState("Nothing here yet."); return; }
      renderTable(res, rows);
    } catch (e) {
      errorState(e.message || "Failed to load.", loadList);
    }
  }

  function renderTable(res, rows) {
    const showTrash = $("#show-trash").checked;
    const head = res.columns.map((c) => `<th>${esc(c.title)}</th>`).join("") + "<th></th>";
    const body = rows.map((r) => {
      const cells = res.columns.map((c) => `<td>${c.render ? c.render(r) : esc(r[c.key])}</td>`).join("");
      let actions = "";
      if (res.rowActions) actions += res.rowActions(r);
      if (r.is_deleted) {
        if (CAN_MANAGE) {
          actions += `<button type="button" class="btn-ghost btn-xs" data-restore="${r.id}">Restore</button>`;
        }
      } else if (canEditRow(res, r)) {
        actions += `<button type="button" class="btn-ghost btn-xs" data-edit="${r.id}">Edit</button>`;
        actions += `<button type="button" class="btn-ghost btn-xs" data-del="${r.id}">Delete</button>`;
      }
      return `<tr${r.is_deleted ? ' class="row-deleted"' : ""}>${cells}<td class="row-actions">${actions}</td></tr>`;
    }).join("");
    setState(`<div class="table-wrap"><table class="data-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`);
    panel.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => openModal(res, b.dataset.edit));
    panel.querySelectorAll("[data-del]").forEach((b) => b.onclick = () => del(res, b.dataset.del));
    panel.querySelectorAll("[data-restore]").forEach((b) => b.onclick = () => restore(res, b.dataset.restore));
    panel.querySelectorAll("[data-run]").forEach((b) => b.onclick = () => runNow(b.dataset.run));
  }

  // ---- Modal --------------------------------------------------------------
  const modalBack = $("#modal-back");
  const form = $("#form");
  let editing = null;

  function fieldControl(f, val) {
    const id = "f_" + f.name;
    const v = val == null ? (f.default != null ? f.default : "") : val;
    if (f.type === "textarea")
      return `<textarea id="${id}" name="${f.name}" class="input">${esc(v)}</textarea>`;
    if (f.type === "checkbox")
      return `<input id="${id}" name="${f.name}" type="checkbox" ${v ? "checked" : ""} />`;
    if (f.type === "select") {
      const opts = f.options.map((o) => `<option value="${o}" ${o === v ? "selected" : ""}>${esc(o)}</option>`).join("");
      return `<select id="${id}" name="${f.name}" class="input">${opts}</select>`;
    }
    if (f.type === "ref") {
      const items = REF[f.source] || [];
      const blank = f.allowBlank ? '<option value="">—</option>' : "";
      const opts = items.map((i) => `<option value="${i.id}" ${i.id === v ? "selected" : ""}>${esc(i.name)}</option>`).join("");
      return `<select id="${id}" name="${f.name}" class="input">${blank}${opts}</select>`;
    }
    if (f.type === "fk") {
      const items = f.source === "properties" ? PROPERTIES : UNITS;
      const blank = f.allowBlank ? '<option value="">—</option>' : "";
      const opts = items.map((i) => {
        const label = f.source === "properties" ? `#${i.property_number}, ${i.name}` : `${i.property_number} / ${i.unit_number}`;
        return `<option value="${i.id}" ${i.id === v ? "selected" : ""}>${esc(label)}</option>`;
      }).join("");
      return `<select id="${id}" name="${f.name}" class="input">${blank}${opts}</select>`;
    }
    if (f.type === "user") {
      const blank = '<option value="">—</option>';
      const opts = USERS.map((u) => `<option value="${u.id}" ${u.id === v ? "selected" : ""}>${esc(u.display_name || u.email)}</option>`).join("");
      return `<select id="${id}" name="${f.name}" class="input">${blank}${opts}</select>`;
    }
    const dt = f.type === "datetime-local" && v ? new Date(v).toISOString().slice(0, 16) : v;
    return `<input id="${id}" name="${f.name}" type="${f.type || "text"}" class="input" value="${esc(dt)}" ${f.step ? `step="${f.step}"` : ""} />`;
  }

  function openModal(res, id) {
    editing = null;
    const fields = res.fields();
    const render = (data) => {
      editing = data;
      $("#modal-title").textContent = (data ? "Edit " : "New ") + res.label.toLowerCase();
      $("#modal-sub").textContent = data && data.number ? data.number : "";
      $("#form-fields").innerHTML = fields.map((f) => {
        const wrap = f.half ? "field half" : "field";
        return `<div class="${wrap}"><label for="f_${f.name}">${esc(f.label)}</label>${fieldControl(f, data ? data[f.name] : undefined)}<small class="field-err" data-err="${f.name}"></small></div>`;
      }).join("");
      modalBack.hidden = false;
    };
    if (id) {
      api(res.endpoint + id + "/").then(render).catch((e) => toast(e.message, "error"));
    } else {
      render(null);
    }
    form.dataset.tab = currentTab;
  }

  function closeModal() { modalBack.hidden = true; editing = null; }

  form.onsubmit = async (e) => {
    e.preventDefault();
    const res = RESOURCES[currentTab];
    const fields = res.fields();
    const payload = {};
    fields.forEach((f) => {
      const el = $("#f_" + f.name);
      if (!el) return;
      if (f.type === "checkbox") { payload[f.name] = el.checked; return; }
      let v = el.value;
      if (v === "") { if (!f.required) { payload[f.name] = null; } return; }
      if (f.type === "number") v = Number(v);
      payload[f.name] = v;
    });
    panel.querySelectorAll(".field-err").forEach((s) => s.textContent = "");
    try {
      const method = editing ? "PATCH" : "POST";
      const url = editing ? res.endpoint + editing.id + "/" : res.endpoint;
      await api(url, { method, headers: csrfHeaders(), body: JSON.stringify(payload) });
      closeModal();
      toast((editing ? "Saved" : "Created") + " " + res.label.toLowerCase(), "ok");
      loadList();
    } catch (err) {
      if (err.status === 400 && err.body) {
        Object.keys(err.body).forEach((k) => {
          const s = $(`[data-err="${k}"]`);
          if (s) s.textContent = [].concat(err.body[k]).join(" ");
        });
        toast("Please fix the errors.", "error");
      } else {
        toast(err.message || "Save failed.", "error");
      }
    }
  };

  async function del(res, id) {
    try {
      await api(res.endpoint + id + "/", { method: "DELETE", headers: csrfHeaders() });
      // Restoring from trash is a management action; only offer undo to managers.
      const undo = CAN_MANAGE
        ? async () => {
            await api(res.endpoint + id + "/restore/", { method: "POST", headers: csrfHeaders() });
            loadList();
          }
        : undefined;
      toast(res.label + " deleted", "ok", undo);
      loadList();
    } catch (e) { toast(e.message || "Delete failed.", "error"); }
  }
  async function restore(res, id) {
    try {
      await api(res.endpoint + id + "/restore/", { method: "POST", headers: csrfHeaders() });
      toast(res.label + " restored", "ok");
      loadList();
    } catch (e) { toast(e.message || "Restore failed.", "error"); }
  }
  async function runNow(id) {
    try {
      const r = await api("/api/maintenance-schedules/" + id + "/run-now/", { method: "POST", headers: csrfHeaders() });
      toast(r.generated ? "Work order generated" : "Nothing generated", "ok");
      loadList();
    } catch (e) { toast(e.message || "Run failed.", "error"); }
  }

  // ---- Toasts -------------------------------------------------------------
  function toast(msg, kind, undo) {
    const stack = $("#toasts");
    const el = document.createElement("div");
    el.className = "toast " + (kind || "");
    el.innerHTML = `<span>${esc(msg)}</span>`;
    if (undo) {
      const b = document.createElement("button");
      b.className = "toast-undo"; b.textContent = "Undo";
      b.onclick = () => { undo(); el.remove(); };
      el.appendChild(b);
    }
    stack.appendChild(el);
    setTimeout(() => el.remove(), undo ? 7000 : 3500);
  }

  // ---- Tabs + events ------------------------------------------------------
  function switchTab(tab) {
    currentTab = tab;
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === tab));
    $("#filter-status").parentElement.style.display = tab === "work-orders" ? "" : "none";
    syncNewButton();
    loadList();
  }

  // Creators may raise work orders; recurring schedules remain manage-only.
  function syncNewButton() {
    const btn = $("#btn-new");
    if (!btn) return;
    const allowed = currentTab === "schedules" ? CAN_MANAGE : CAN_CREATE;
    btn.hidden = !allowed;
  }

  document.querySelectorAll(".tab").forEach((t) => t.onclick = () => switchTab(t.dataset.tab));
  let searchTimer;
  $("#search").oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadList, 250); };
  $("#filter-status").onchange = loadList;
  $("#filter-priority").onchange = loadList;
  $("#show-trash").onchange = loadList;
  $("#modal-cancel").onclick = closeModal;
  modalBack.onclick = (e) => { if (e.target === modalBack) closeModal(); };
  const btnNew = $("#btn-new");
  if (btnNew) { btnNew.onclick = () => openModal(RESOURCES[currentTab]); syncNewButton(); }

  // ---- Init ---------------------------------------------------------------
  (async function init() {
    loading();
    try {
      await Promise.all([loadRefs(), loadProps(), loadUnits(), loadUsers()]);
      loadList();
    } catch (e) {
      errorState("Could not initialize. " + (e.message || ""), init);
    }
  })();
})();
