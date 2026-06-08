/* Groundskeeper™, Time, Mileage & Reimbursement UI (Step 11)
 * Vanilla JS client over the DRF /api/ timetracking endpoints.
 * Tabs (time entries / mileage / reimbursements), search + status filter,
 * loading/empty/error states, create/edit modals with geo capture + nested
 * receipt lines, soft delete + undo, and the submit → approve/reject → paid
 * approval workflow (plus clock-in/clock-out for shifts).
 */
(function () {
  "use strict";

  const CAN_MANAGE = !!window.GK_CAN_MANAGE;       // reimbursements
  const CAN_APPROVE = !!window.GK_CAN_APPROVE;
  const CAN_LOG_TIME = !!window.GK_CAN_LOG_TIME;
  const CAN_LOG_MILEAGE = !!window.GK_CAN_LOG_MILEAGE;
  const $ = (sel, root) => (root || document).querySelector(sel);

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
  const fmtDateTime = (s) => (s ? new Date(s).toLocaleString() : "");
  const dollarsToCents = (v) => (v === "" || v == null ? null : Math.round(parseFloat(v) * 100));
  const centsToDollars = (c) => (c == null ? "" : (c / 100).toFixed(2));
  const fmtMinutes = (m) => {
    if (m == null) return "—";
    const h = Math.floor(m / 60), r = m % 60;
    return (h ? h + "h " : "") + r + "m";
  };

  function statusBadge(text) {
    const map = {
      draft: "#9ca3af", submitted: "#3b82f6", approved: "#10b981",
      rejected: "#ef4444", paid: "#10b981",
    };
    return `<span class="wo-chip" style="--chip:${map[text] || "#9ca3af"}">${esc(text)}</span>`;
  }

  // ---- Reference + FK caches ----------------------------------------------
  let REF = { mileage_rate: [], expense_category: [] };
  let PROPERTIES = [], UNITS = [], WORKORDERS = [], EXPENSES = [];

  async function loadRefs() {
    const [rates, cats] = await Promise.all([
      api("/api/reference/mileage-rates/?ordering=sort_order&page_size=200"),
      api("/api/reference/expense-categories/?ordering=sort_order&page_size=200"),
    ]);
    REF.mileage_rate = rates.results || rates;
    REF.expense_category = cats.results || cats;
  }
  async function loadProps() {
    const data = await api("/api/properties/?ordering=property_number&page_size=200");
    PROPERTIES = data.results || data;
  }
  async function loadUnits() {
    const data = await api("/api/units/?ordering=unit_number&page_size=500");
    UNITS = data.results || data;
  }
  async function loadWorkOrders() {
    try {
      const data = await api("/api/work-orders/?ordering=-created_at&page_size=200");
      WORKORDERS = data.results || data;
    } catch (e) { WORKORDERS = []; }
  }
  async function loadExpenses() {
    try {
      const data = await api("/api/expenses/?status=approved&ordering=-created_at&page_size=200");
      EXPENSES = data.results || data;
    } catch (e) { EXPENSES = []; }
  }

  // ---- Resource definitions -----------------------------------------------
  const STATUS_OPTS = ["draft", "submitted", "approved", "rejected", "paid"];

  const RESOURCES = {
    "time-entries": {
      label: "Time entry", endpoint: "/api/time-entries/",
      canManage: () => CAN_LOG_TIME,
      columns: [
        { key: "user_label", title: "Person", render: (r) => esc(r.user_label || "—") },
        { key: "property_label", title: "Property", render: (r) => esc(r.property_label || "—") },
        { key: "clock_in_at", title: "In", render: (r) => fmtDateTime(r.clock_in_at) },
        { key: "clock_out_at", title: "Out", render: (r) => (r.clock_out_at ? fmtDateTime(r.clock_out_at) : '<span class="badge muted">open</span>') },
        { key: "duration_minutes", title: "Duration", render: (r) => fmtMinutes(r.duration_minutes) },
        { key: "amount_cents", title: "Amount", render: (r) => money(r.amount_cents) },
        { key: "status", title: "Status", render: (r) => statusBadge(r.status) },
      ],
      fields: () => [
        { name: "property", label: "Property *", type: "fk", source: "properties", required: true },
        { name: "unit", label: "Unit (optional)", type: "fk", source: "units", allowBlank: true, half: true },
        { name: "work_order", label: "Work order", type: "fk", source: "workorders", allowBlank: true, half: true },
        { name: "clock_in_at", label: "Clock in *", type: "datetime-local", required: true, half: true },
        { name: "clock_out_at", label: "Clock out", type: "datetime-local", half: true },
        { name: "break_minutes", label: "Break (min)", type: "number", half: true },
        { name: "hourly_rate_cents", label: "Hourly rate ($)", type: "money", half: true },
        { name: "clock_in_location", label: "Clock-in location", type: "geo" },
        { name: "clock_out_location", label: "Clock-out location", type: "geo" },
        { name: "notes", label: "Notes", type: "textarea" },
      ],
      rowActions: (r) => workflowActions(r, "/api/time-entries/", r.is_open),
    },
    "mileage-logs": {
      label: "Mileage log", endpoint: "/api/mileage-logs/",
      canManage: () => CAN_LOG_MILEAGE,
      columns: [
        { key: "user_label", title: "Person", render: (r) => esc(r.user_label || "—") },
        { key: "property_label", title: "Property", render: (r) => esc(r.property_label || "—") },
        { key: "trip_date", title: "Date", render: (r) => fmtDate(r.trip_date) },
        { key: "purpose", title: "Purpose", render: (r) => esc(r.purpose || "—") },
        { key: "distance_miles", title: "Miles", render: (r) => esc(r.distance_miles) },
        { key: "rate_cents_per_mile", title: "Rate", render: (r) => (r.rate_cents_per_mile != null ? "$" + (Number(r.rate_cents_per_mile) / 100).toFixed(3) + "/mi" : "—") },
        { key: "amount_cents", title: "Amount", render: (r) => money(r.amount_cents) },
        { key: "status", title: "Status", render: (r) => statusBadge(r.status) },
      ],
      fields: () => [
        { name: "property", label: "Property *", type: "fk", source: "properties", required: true },
        { name: "unit", label: "Unit (optional)", type: "fk", source: "units", allowBlank: true, half: true },
        { name: "work_order", label: "Work order", type: "fk", source: "workorders", allowBlank: true, half: true },
        { name: "trip_date", label: "Trip date *", type: "date", required: true, half: true },
        { name: "rate", label: "Mileage rate", type: "ref", source: "mileage_rate", allowBlank: true, half: true },
        { name: "distance_miles", label: "Distance (miles) *", type: "number", required: true, half: true },
        { name: "purpose", label: "Purpose", half: true },
        { name: "start_address", label: "Start address", half: true },
        { name: "end_address", label: "End address", half: true },
        { name: "start_location", label: "Start location", type: "geo" },
        { name: "end_location", label: "End location", type: "geo" },
        { name: "route", label: "Route (one 'lat, lng' per line)", type: "route" },
        { name: "notes", label: "Notes", type: "textarea" },
      ],
      rowActions: (r) => workflowActions(r, "/api/mileage-logs/", false),
    },
    reimbursements: {
      label: "Reimbursement", endpoint: "/api/reimbursements/",
      canManage: () => CAN_MANAGE,
      columns: [
        { key: "number", title: "#" },
        { key: "user_label", title: "Person", render: (r) => esc(r.user_label || "—") },
        { key: "title", title: "Title", render: (r) => esc(r.title || "—") },
        { key: "expenses_total_cents", title: "Expenses", render: (r) => money(r.expenses_total_cents) },
        { key: "mileage_total_cents", title: "Mileage", render: (r) => money(r.mileage_total_cents) },
        { key: "out_of_pocket_total_cents", title: "Receipts", render: (r) => money(r.out_of_pocket_total_cents) },
        { key: "total_cents", title: "Total", render: (r) => money(r.total_cents) },
        { key: "status", title: "Status", render: (r) => statusBadge(r.status) },
      ],
      fields: () => [
        { name: "title", label: "Title *", required: true },
        { name: "description", label: "Description", type: "textarea" },
        { name: "expense_ids", label: "Approved expenses", type: "multifk", source: "expenses" },
        {
          name: "line_items", label: "Out-of-pocket receipts", type: "lines",
          cols: [
            { name: "description", label: "Description", type: "text" },
            { name: "category", label: "Category", type: "ref", source: "expense_category", width: "150px" },
            { name: "amount_cents", label: "Amount ($)", type: "money", width: "120px" },
            { name: "incurred_on", label: "Date", type: "date", width: "150px" },
          ],
        },
        { name: "notes", label: "Notes", type: "textarea" },
      ],
      rowActions: (r) => {
        let a = "";
        if ((r.status === "draft" || r.status === "rejected") && RESOURCES.reimbursements.canManage())
          a += `<button type="button" class="btn-ghost btn-xs" data-submit="${r.id}">Submit</button>`;
        if (r.status === "submitted" && CAN_APPROVE) {
          a += `<button type="button" class="btn-ghost btn-xs" data-approve="${r.id}">Approve</button>`;
          a += `<button type="button" class="btn-ghost btn-xs" data-reject="${r.id}">Reject</button>`;
        }
        if (r.status === "approved" && CAN_APPROVE)
          a += `<button type="button" class="btn-ghost btn-xs" data-paid="${r.id}">Mark paid</button>`;
        return a;
      },
    },
  };

  // Shared submit/approve/reject buttons for time + mileage rows.
  function workflowActions(r, endpoint, showClockOut) {
    let a = "";
    if (showClockOut)
      a += `<button type="button" class="btn-ghost btn-xs" data-clockout="${r.id}">Clock out</button>`;
    if ((r.status === "draft" || r.status === "rejected") && !r.is_open)
      a += `<button type="button" class="btn-ghost btn-xs" data-submit="${r.id}">Submit</button>`;
    if (r.status === "submitted" && CAN_APPROVE) {
      a += `<button type="button" class="btn-ghost btn-xs" data-approve="${r.id}">Approve</button>`;
      a += `<button type="button" class="btn-ghost btn-xs" data-reject="${r.id}">Reject</button>`;
    }
    return a;
  }

  // ---- State --------------------------------------------------------------
  let currentTab = "time-entries";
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
    const st = $("#filter-status").value;
    if (st) params.set("status", st);
    if ($("#show-trash").checked) params.set("include_deleted", "true");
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
    const canManage = res.canManage();
    const head = res.columns.map((c) => `<th>${esc(c.title)}</th>`).join("") + "<th></th>";
    const body = rows.map((r) => {
      const cells = res.columns.map((c) => `<td>${c.render ? c.render(r) : esc(r[c.key])}</td>`).join("");
      let actions = "";
      if (res.rowActions && !r.is_deleted) actions += res.rowActions(r);
      const editable = canManage && (r.status === "draft" || r.status === "rejected" || currentTab === "reimbursements" && r.status === "draft");
      if (canManage) {
        if (r.is_deleted) {
          actions += `<button type="button" class="btn-ghost btn-xs" data-restore="${r.id}">Restore</button>`;
        } else {
          if (r.status === "draft" || r.status === "rejected")
            actions += `<button type="button" class="btn-ghost btn-xs" data-edit="${r.id}">Edit</button>`;
          actions += `<button type="button" class="btn-ghost btn-xs" data-del="${r.id}">Delete</button>`;
        }
      }
      return `<tr${r.is_deleted ? ' class="row-deleted"' : ""}>${cells}<td class="row-actions">${actions}</td></tr>`;
    }).join("");
    setState(`<div class="table-wrap"><table class="data-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`);
    panel.querySelectorAll("[data-edit]").forEach((b) => b.onclick = () => openModal(res, b.dataset.edit));
    panel.querySelectorAll("[data-del]").forEach((b) => b.onclick = () => del(res, b.dataset.del));
    panel.querySelectorAll("[data-restore]").forEach((b) => b.onclick = () => restore(res, b.dataset.restore));
    panel.querySelectorAll("[data-submit]").forEach((b) => b.onclick = () => act(res, b.dataset.submit, "submit", "Submitted"));
    panel.querySelectorAll("[data-approve]").forEach((b) => b.onclick = () => act(res, b.dataset.approve, "approve", "Approved"));
    panel.querySelectorAll("[data-reject]").forEach((b) => b.onclick = () => rejectRow(res, b.dataset.reject));
    panel.querySelectorAll("[data-clockout]").forEach((b) => b.onclick = () => act(res, b.dataset.clockout, "clock-out", "Clocked out"));
    panel.querySelectorAll("[data-paid]").forEach((b) => b.onclick = () => markPaid(res, b.dataset.paid));
  }

  // ---- Modal --------------------------------------------------------------
  const modalBack = $("#modal-back");
  const form = $("#form");
  let editing = null;

  function fkItems(source) {
    return source === "properties" ? PROPERTIES
      : source === "units" ? UNITS
      : source === "expenses" ? EXPENSES
      : WORKORDERS;
  }
  function fkLabel(source, i) {
    if (source === "properties") return `#${i.property_number}, ${i.name}`;
    if (source === "units") return `${i.property_number} / ${i.unit_number}`;
    if (source === "expenses") return `${i.number}, ${i.title} (${money(i.total_cents)})`;
    return `${i.number}, ${i.title}`;
  }
  function fkOptions(source, v) {
    return fkItems(source).map((i) =>
      `<option value="${i.id}" ${i.id === v ? "selected" : ""}>${esc(fkLabel(source, i))}</option>`
    ).join("");
  }

  function fieldControl(f, val) {
    const id = "f_" + f.name;
    const v = val == null ? (f.default != null ? f.default : "") : val;
    if (f.type === "textarea")
      return `<textarea id="${id}" name="${f.name}" class="input">${esc(v)}</textarea>`;
    if (f.type === "select") {
      const opts = f.options.map((o) => `<option value="${o}" ${o === v ? "selected" : ""}>${esc(o || "—")}</option>`).join("");
      return `<select id="${id}" name="${f.name}" class="input">${opts}</select>`;
    }
    if (f.type === "ref") {
      const items = REF[f.source] || [];
      const blank = f.allowBlank ? '<option value="">—</option>' : "";
      const opts = items.map((i) => `<option value="${i.id}" ${i.id === v ? "selected" : ""}>${esc(i.name)}</option>`).join("");
      return `<select id="${id}" name="${f.name}" class="input">${blank}${opts}</select>`;
    }
    if (f.type === "fk") {
      const blank = f.allowBlank ? '<option value="">—</option>' : "";
      return `<select id="${id}" name="${f.name}" class="input">${blank}${fkOptions(f.source, v)}</select>`;
    }
    if (f.type === "multifk") {
      const sel = Array.isArray(v) ? v.map(Number) : [];
      const opts = fkItems(f.source).map((i) =>
        `<option value="${i.id}" ${sel.indexOf(i.id) >= 0 ? "selected" : ""}>${esc(fkLabel(f.source, i))}</option>`
      ).join("");
      return `<select id="${id}" name="${f.name}" class="input" multiple size="4">${opts}</select>`;
    }
    if (f.type === "money") {
      const dv = v === "" || v == null ? "" : centsToDollars(v);
      return `<input id="${id}" name="${f.name}" type="number" step="0.01" min="0" class="input" value="${esc(dv)}" />`;
    }
    if (f.type === "geo") {
      const lat = v && v.latitude != null ? v.latitude : "";
      const lng = v && v.longitude != null ? v.longitude : "";
      return `<div id="${id}" data-geo="${f.name}" style="display:flex;gap:.5rem;">
        <input class="input" data-geo-lat type="number" step="any" placeholder="Latitude" value="${esc(lat)}" />
        <input class="input" data-geo-lng type="number" step="any" placeholder="Longitude" value="${esc(lng)}" />
      </div>`;
    }
    if (f.type === "route") {
      const text = Array.isArray(v) ? v.map((c) => `${c[1]}, ${c[0]}`).join("\n") : "";
      return `<textarea id="${id}" name="${f.name}" class="input" placeholder="lat, lng">${esc(text)}</textarea>`;
    }
    if (f.type === "lines") return `<div id="${id}" data-lines="${f.name}"></div>`;
    return `<input id="${id}" name="${f.name}" type="${f.type || "text"}" class="input" value="${esc(v)}" />`;
  }

  // Nested receipt-line editor ----------------------------------------------
  function renderLines(field, rows) {
    const host = $("#f_" + field.name);
    if (!host) return;
    host.innerHTML = "";
    const list = document.createElement("div");
    list.className = "acct-lines";
    host.appendChild(list);
    (rows || []).forEach((row) => addLineRow(field, list, row));
    const add = document.createElement("button");
    add.type = "button"; add.className = "btn-ghost btn-xs"; add.textContent = "+ Add receipt";
    add.onclick = () => addLineRow(field, list, {});
    host.appendChild(add);
  }
  function addLineRow(field, list, row) {
    const wrap = document.createElement("div");
    wrap.className = "acct-line-row";
    wrap.innerHTML = field.cols.map((c) => {
      const cv = row[c.name];
      if (c.type === "ref") {
        const items = REF[c.source] || [];
        const opts = '<option value="">—</option>' + items.map((i) => `<option value="${i.id}" ${i.id === cv ? "selected" : ""}>${esc(i.name)}</option>`).join("");
        return `<select class="input" data-col="${c.name}" style="width:${c.width || "auto"}">${opts}</select>`;
      }
      let dv = cv == null ? (c.default != null ? c.default : "") : cv;
      if (c.type === "money") dv = dv === "" ? "" : centsToDollars(dv);
      const step = c.type === "money" ? 'step="0.01"' : "";
      const type = c.type === "money" ? "number" : (c.type || "text");
      return `<input class="input" data-col="${c.name}" type="${type}" ${step} value="${esc(dv)}" placeholder="${esc(c.label)}" style="width:${c.width || "auto"}" />`;
    }).join("") + `<button type="button" class="btn-ghost btn-xs acct-line-del">✕</button>`;
    if (row.id) wrap.dataset.id = row.id;
    wrap.querySelector(".acct-line-del").onclick = () => wrap.remove();
    list.appendChild(wrap);
  }
  function collectLines(field) {
    const host = $("#f_" + field.name);
    if (!host) return [];
    return Array.from(host.querySelectorAll(".acct-line-row")).map((wrap, idx) => {
      const obj = { sort_order: idx };
      if (wrap.dataset.id) obj.id = Number(wrap.dataset.id);
      field.cols.forEach((c) => {
        const el = wrap.querySelector(`[data-col="${c.name}"]`);
        if (!el) return;
        let v = el.value;
        if (c.type === "money") obj[c.name] = v === "" ? 0 : dollarsToCents(v);
        else if (c.type === "ref") obj[c.name] = v === "" ? null : Number(v);
        else obj[c.name] = v === "" ? null : v;
      });
      return obj;
    }).filter((o) => (o.description || "").trim() !== "");
  }

  function collectGeo(name) {
    const host = document.querySelector(`[data-geo="${name}"]`);
    if (!host) return undefined;
    const lat = host.querySelector("[data-geo-lat]").value;
    const lng = host.querySelector("[data-geo-lng]").value;
    if (lat === "" || lng === "") return null;
    return { latitude: Number(lat), longitude: Number(lng) };
  }
  function collectRoute(name) {
    const el = $("#f_" + name);
    if (!el) return undefined;
    const txt = el.value.trim();
    if (!txt) return null;
    const coords = txt.split(/\n+/).map((line) => {
      const parts = line.split(",").map((p) => parseFloat(p.trim()));
      if (parts.length !== 2 || parts.some(isNaN)) return null;
      return [parts[1], parts[0]]; // -> [lng, lat]
    }).filter(Boolean);
    return coords.length >= 2 ? coords : null;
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
      fields.filter((f) => f.type === "lines").forEach((f) => renderLines(f, data ? data[f.name] : []));
      modalBack.hidden = false;
    };
    if (id) {
      api(res.endpoint + id + "/").then(render).catch((e) => toast(e.message, "error"));
    } else {
      render(null);
    }
  }
  function closeModal() { modalBack.hidden = true; editing = null; }

  form.onsubmit = async (e) => {
    e.preventDefault();
    const res = RESOURCES[currentTab];
    const fields = res.fields();
    const payload = {};
    fields.forEach((f) => {
      if (f.type === "lines") { payload[f.name] = collectLines(f); return; }
      if (f.type === "geo") { const g = collectGeo(f.name); if (g !== undefined) payload[f.name] = g; return; }
      if (f.type === "route") { const rt = collectRoute(f.name); if (rt !== undefined) payload[f.name] = rt; return; }
      if (f.type === "multifk") {
        const el = $("#f_" + f.name);
        payload[f.name] = Array.from(el.selectedOptions).map((o) => Number(o.value));
        return;
      }
      const el = $("#f_" + f.name);
      if (!el) return;
      let v = el.value;
      if (v === "") { if (!f.required) payload[f.name] = (f.type === "money" ? 0 : null); return; }
      if (f.type === "money") v = dollarsToCents(v);
      else if (f.type === "number") v = Number(v);
      payload[f.name] = v;
    });
    $("#form-fields").querySelectorAll(".field-err").forEach((s) => s.textContent = "");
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

  // ---- Row actions --------------------------------------------------------
  async function del(res, id) {
    try {
      await api(res.endpoint + id + "/", { method: "DELETE", headers: csrfHeaders() });
      toast(res.label + " deleted", "ok", async () => {
        await api(res.endpoint + id + "/restore/", { method: "POST", headers: csrfHeaders() });
        loadList();
      });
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
  async function act(res, id, path, okMsg, body) {
    try {
      await api(res.endpoint + id + "/" + path + "/", {
        method: "POST", headers: csrfHeaders(),
        body: body ? JSON.stringify(body) : undefined,
      });
      toast(okMsg, "ok");
      loadList();
    } catch (e) { toast(e.message || "Action failed.", "error"); }
  }
  function rejectRow(res, id) {
    const reason = window.prompt("Rejection reason (optional):", "");
    if (reason === null) return;
    act(res, id, "reject", "Rejected", { reason });
  }
  function markPaid(res, id) {
    const ref = window.prompt("Payout reference (e.g. cheque / ACH #):", "");
    if (ref === null) return;
    const method = window.prompt("Payout method (card / cash / check / ach):", "ach");
    if (method === null) return;
    act(res, id, "mark-paid", "Marked paid", { payout_reference: ref, payout_method: method });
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
  function syncToolbar() {
    const res = RESOURCES[currentTab];
    const btnNew = $("#btn-new");
    const btnClock = $("#btn-clock");
    btnNew.hidden = !res.canManage();
    btnClock.hidden = !(currentTab === "time-entries" && CAN_LOG_TIME);
  }
  function switchTab(tab) {
    currentTab = tab;
    document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === tab));
    $("#search").value = "";
    $("#filter-status").value = "";
    syncToolbar();
    loadList();
  }
  document.querySelectorAll(".tab").forEach((t) => t.onclick = () => switchTab(t.dataset.tab));
  let searchTimer;
  $("#search").oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadList, 250); };
  $("#filter-status").onchange = loadList;
  $("#show-trash").onchange = loadList;
  $("#modal-cancel").onclick = closeModal;
  modalBack.onclick = (e) => { if (e.target === modalBack) closeModal(); };
  $("#btn-new").onclick = () => openModal(RESOURCES[currentTab]);
  $("#btn-clock").onclick = async () => {
    const res = RESOURCES["time-entries"];
    const propId = await pickProperty();
    if (!propId) return;
    try {
      await api("/api/time-entries/clock-in/", {
        method: "POST", headers: csrfHeaders(),
        body: JSON.stringify({ property: propId }),
      });
      toast("Clocked in", "ok");
      if (currentTab === "time-entries") loadList();
    } catch (e) { toast(e.message || "Clock-in failed.", "error"); }
  };
  function pickProperty() {
    if (!PROPERTIES.length) { toast("No properties available.", "error"); return Promise.resolve(null); }
    const list = PROPERTIES.map((p) => `${p.id}: #${p.property_number} ${p.name}`).join("\n");
    const ans = window.prompt("Clock in at which property?\n" + list + "\n\nEnter property id:", String(PROPERTIES[0].id));
    if (ans === null) return Promise.resolve(null);
    return Promise.resolve(Number(ans));
  }

  // ---- Init ---------------------------------------------------------------
  (async function init() {
    loading();
    try {
      await Promise.all([loadRefs(), loadProps(), loadUnits(), loadWorkOrders(), loadExpenses()]);
      syncToolbar();
      loadList();
    } catch (e) {
      errorState("Could not initialize. " + (e.message || ""), init);
    }
  })();
})();
