/* Groundskeeper™, Properties & Units UI (Step 6)
 * Vanilla JS client over the DRF /api/ portfolio endpoints.
 * Handles tabs, search, loading/empty/error states, CRUD modals,
 * and soft delete with undo toasts.
 */
(function () {
  "use strict";

  const CAN_MANAGE = !!window.GK_CAN_MANAGE;
  const $ = (sel, root) => (root || document).querySelector(sel);

  // ---- CSRF ---------------------------------------------------------------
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

  // ---- API ----------------------------------------------------------------
  async function api(url, opts) {
    const res = await fetch(url, Object.assign({ credentials: "same-origin" }, opts));
    if (res.status === 204) return null;
    let body = null;
    try { body = await res.json(); } catch (e) { /* no body */ }
    if (!res.ok) {
      const err = new Error((body && (body.detail || JSON.stringify(body))) || res.statusText);
      err.status = res.status;
      err.body = body;
      throw err;
    }
    return body;
  }

  // ---- Resource definitions ----------------------------------------------
  const STATUS_CLASS = {
    active: "ok", occupied: "ok", ended: "muted", inactive: "muted",
    archived: "muted", vacant: "warn", maintenance: "warn", unavailable: "muted",
    pending: "warn", evicted: "warn", unavailable_: "muted",
  };
  const money = (c) => (c == null ? "" : "$" + (c / 100).toLocaleString(undefined, { minimumFractionDigits: 2 }));
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (m) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  const badge = (v) => v ? `<span class="badge ${STATUS_CLASS[v] || ""}">${esc(v)}</span>` : "";

  let PROPERTIES = []; // cache for select inputs
  let UNITS = [];

  const RESOURCES = {
    properties: {
      label: "Property", endpoint: "/api/properties/",
      columns: [
        { key: "property_number", title: "Property #" },
        { key: "name", title: "Name" },
        { key: "property_type", title: "Type" },
        { key: "status", title: "Status", render: (r) => badge(r.status) },
        { key: "city", title: "City" },
        { key: "unit_count", title: "Units" },
      ],
      fields: [
        { name: "property_number", label: "Property number *", required: true },
        { name: "name", label: "Name *", required: true },
        { name: "property_type", label: "Type", type: "select",
          options: ["residential", "commercial", "mixed_use", "industrial", "land", "other"] },
        { name: "status", label: "Status", type: "select", options: ["active", "inactive", "archived"] },
        { name: "address_line1", label: "Address", half: true },
        { name: "address_line2", label: "Address 2", half: true },
        { name: "city", label: "City", half: true },
        { name: "state", label: "State", half: true },
        { name: "postal_code", label: "Postal code", half: true },
        { name: "country", label: "Country", half: true, default: "US" },
        { name: "latitude", label: "Latitude", type: "number", step: "any", half: true },
        { name: "longitude", label: "Longitude", type: "number", step: "any", half: true },
        { name: "year_built", label: "Year built", type: "number", half: true },
        { name: "notes", label: "Notes", type: "textarea" },
      ],
    },
    units: {
      label: "Unit", endpoint: "/api/units/",
      columns: [
        { key: "property_number", title: "Property #" },
        { key: "unit_number", title: "Unit" },
        { key: "status", title: "Status", render: (r) => badge(r.status) },
        { key: "bedrooms", title: "Beds" },
        { key: "bathrooms", title: "Baths" },
        { key: "square_feet", title: "Sq ft" },
        { key: "market_rent_cents", title: "Rent", render: (r) => money(r.market_rent_cents) },
      ],
      fields: [
        { name: "property", label: "Property *", type: "fk", source: "properties", required: true },
        { name: "unit_number", label: "Unit number *", required: true },
        { name: "floor", label: "Floor", half: true },
        { name: "status", label: "Status", type: "select", options: ["vacant", "occupied", "maintenance", "unavailable"] },
        { name: "bedrooms", label: "Bedrooms", type: "number", half: true },
        { name: "bathrooms", label: "Bathrooms", type: "number", step: "0.5", half: true },
        { name: "square_feet", label: "Square feet", type: "number", half: true },
        { name: "market_rent_cents", label: "Market rent (cents)", type: "number", half: true },
        { name: "notes", label: "Notes", type: "textarea" },
      ],
    },
    appliances: {
      label: "Appliance", endpoint: "/api/appliances/",
      columns: [
        { key: "name", title: "Name" },
        { key: "category", title: "Category" },
        { key: "make", title: "Make" },
        { key: "model_number", title: "Model" },
        { key: "serial_number", title: "Serial" },
        { key: "warranty_expires_on", title: "Warranty" },
      ],
      fields: [
        { name: "property", label: "Property *", type: "fk", source: "properties", required: true },
        { name: "unit", label: "Unit (optional)", type: "fk", source: "units", allowBlank: true },
        { name: "name", label: "Name *", required: true },
        { name: "category", label: "Category", half: true },
        { name: "make", label: "Make", half: true },
        { name: "model_number", label: "Model number", half: true },
        { name: "serial_number", label: "Serial number", half: true },
        { name: "installed_on", label: "Installed on", type: "date", half: true },
        { name: "warranty_expires_on", label: "Warranty expires", type: "date", half: true },
        { name: "notes", label: "Notes", type: "textarea" },
      ],
    },
    tenancies: {
      label: "Tenancy", endpoint: "/api/tenancies/",
      columns: [
        { key: "tenant_name", title: "Tenant" },
        { key: "property_number", title: "Property #" },
        { key: "unit_number", title: "Unit" },
        { key: "status", title: "Status", render: (r) => badge(r.status) },
        { key: "lease_start", title: "Start" },
        { key: "lease_end", title: "End" },
        { key: "monthly_rent_cents", title: "Rent", render: (r) => money(r.monthly_rent_cents) },
      ],
      fields: [
        { name: "unit", label: "Unit *", type: "fk", source: "units", required: true },
        { name: "tenant_name", label: "Tenant name *", required: true },
        { name: "tenant_email", label: "Email", type: "email", half: true },
        { name: "tenant_phone", label: "Phone", half: true },
        { name: "status", label: "Status", type: "select", options: ["pending", "active", "ended", "evicted"] },
        { name: "lease_start", label: "Lease start", type: "date", half: true },
        { name: "lease_end", label: "Lease end", type: "date", half: true },
        { name: "monthly_rent_cents", label: "Monthly rent (cents)", type: "number", half: true },
        { name: "deposit_cents", label: "Deposit (cents)", type: "number", half: true },
        { name: "notes", label: "Notes", type: "textarea" },
      ],
    },
  };

  // ---- App state ----------------------------------------------------------
  let activeTab = "properties";
  let searchTerm = "";
  let showTrash = false;
  let searchTimer = null;

  const panel = $("#panel");

  // ---- Toasts -------------------------------------------------------------
  const toastStack = $("#toasts");
  function toast(message, opts) {
    opts = opts || {};
    const el = document.createElement("div");
    el.className = "toast" + (opts.variant ? " " + opts.variant : "");
    el.innerHTML = `<span class="msg">${esc(message)}</span>`;
    if (opts.actionLabel) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = opts.actionLabel;
      btn.addEventListener("click", () => { clearTimeout(timer); el.remove(); opts.onAction && opts.onAction(); });
      el.appendChild(btn);
    }
    toastStack.appendChild(el);
    const timer = setTimeout(() => el.remove(), opts.duration || 6000);
    return el;
  }

  // ---- Rendering ----------------------------------------------------------
  function setState(html, cls) {
    panel.innerHTML = `<div class="table-wrap"><div class="state ${cls || ""}">${html}</div></div>`;
  }
  function loadingState() {
    setState(`<div class="spinner" role="status" aria-label="Loading"></div><div>Loading…</div>`);
  }
  function errorState(msg, retry) {
    setState(`<svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="10"/><line x1="12" y1="8" x2="12" y2="12"/><line x1="12" y1="16" x2="12.01" y2="16"/></svg>
      <div><strong>Couldn't load ${esc(activeTab)}.</strong></div><div>${esc(msg)}</div>
      <button type="button" class="btn-ghost" id="retry">Try again</button>`, "error");
    const b = $("#retry"); if (b) b.addEventListener("click", retry);
  }
  function emptyState() {
    const cta = (CAN_MANAGE && !showTrash)
      ? `<button type="button" class="btn-primary" id="empty-new">+ Add ${esc(RESOURCES[activeTab].label.toLowerCase())}</button>` : "";
    setState(`<svg width="44" height="44" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6"><path d="M3 21h18M5 21V7l7-4 7 4v14M9 9h.01M9 13h.01M9 17h.01M15 9h.01M15 13h.01M15 17h.01"/></svg>
      <div><strong>${showTrash ? "Trash is empty." : "No " + esc(activeTab) + " yet."}</strong></div>
      <div>${showTrash ? "Deleted records will appear here." : "Get started by adding your first record."}</div>${cta}`);
    const b = $("#empty-new"); if (b) b.addEventListener("click", () => openModal(null));
  }

  function renderTable(rows) {
    const cfg = RESOURCES[activeTab];
    const cols = cfg.columns;
    const head = cols.map((c) => `<th>${esc(c.title)}</th>`).join("") + "<th></th>";
    const body = rows.map((r) => {
      const tds = cols.map((c) => `<td>${c.render ? c.render(r) : esc(r[c.key])}</td>`).join("");
      let actions = "";
      if (showTrash) {
        actions = CAN_MANAGE ? `<button class="btn-sm" data-act="restore" data-id="${r.id}">Restore</button>` : "";
      } else if (CAN_MANAGE) {
        actions = `<button class="btn-sm" data-act="edit" data-id="${r.id}">Edit</button>
                   <button class="btn-sm danger" data-act="delete" data-id="${r.id}">Delete</button>`;
      }
      return `<tr data-id="${r.id}">${tds}<td><div class="row-actions">${actions}</div></td></tr>`;
    }).join("");
    panel.innerHTML = `<div class="table-wrap"><table class="data"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
    panel.querySelectorAll("[data-act]").forEach((btn) => {
      btn.addEventListener("click", () => onRowAction(btn.dataset.act, btn.dataset.id, rows));
    });
  }

  // ---- Data loading -------------------------------------------------------
  async function refreshLookups() {
    try {
      const [p, u] = await Promise.all([
        api("/api/properties/?ordering=property_number&page_size=1000"),
        api("/api/units/?ordering=unit_number&page_size=1000"),
      ]);
      PROPERTIES = (p && p.results) || [];
      UNITS = (u && u.results) || [];
    } catch (e) { /* non-fatal for selects */ }
  }

  async function load() {
    loadingState();
    const cfg = RESOURCES[activeTab];
    const params = new URLSearchParams();
    if (searchTerm) params.set("search", searchTerm);
    if (showTrash) params.set("include_deleted", "true");
    const url = cfg.endpoint + (params.toString() ? "?" + params.toString() : "");
    try {
      const data = await api(url);
      let rows = (data && data.results) || data || [];
      if (showTrash) rows = rows.filter((r) => r.is_deleted);
      if (!rows.length) { emptyState(); return; }
      renderTable(rows);
    } catch (e) {
      if (e.status === 403) {
        errorState("You don't have permission to view this.", load);
      } else {
        errorState(e.message || "Network error.", load);
      }
    }
  }

  // ---- Row actions --------------------------------------------------------
  function onRowAction(act, id, rows) {
    const row = rows.find((r) => String(r.id) === String(id));
    if (act === "edit") openModal(row);
    else if (act === "delete") doDelete(row);
    else if (act === "restore") doRestore(row);
  }

  async function doDelete(row) {
    const cfg = RESOURCES[activeTab];
    try {
      await api(cfg.endpoint + row.id + "/", { method: "DELETE", headers: csrfHeaders() });
      await load();
      toast(`${cfg.label} deleted.`, {
        variant: "success", actionLabel: "Undo", duration: 8000,
        onAction: async () => {
          try {
            await api(cfg.endpoint + row.id + "/restore/", { method: "POST", headers: csrfHeaders() });
            toast(`${cfg.label} restored.`, { variant: "success" });
            await load();
          } catch (e) { toast("Couldn't undo: " + e.message, { variant: "error" }); }
        },
      });
    } catch (e) {
      toast("Delete failed: " + e.message, { variant: "error" });
    }
  }

  async function doRestore(row) {
    const cfg = RESOURCES[activeTab];
    try {
      await api(cfg.endpoint + row.id + "/restore/", { method: "POST", headers: csrfHeaders() });
      toast(`${cfg.label} restored.`, { variant: "success" });
      await load();
    } catch (e) {
      toast("Restore failed: " + e.message, { variant: "error" });
    }
  }

  // ---- Modal / form -------------------------------------------------------
  const modalBack = $("#modal-back");
  const form = $("#form");
  let editingId = null;

  function fkOptions(source, allowBlank) {
    const list = source === "properties" ? PROPERTIES : UNITS;
    let opts = allowBlank ? `<option value="">— none,</option>` : "";
    opts += list.map((it) => {
      const label = source === "properties"
        ? `#${esc(it.property_number)}, ${esc(it.name)}`
        : `${esc(it.property_number)} / ${esc(it.unit_number)}`;
      return `<option value="${it.id}">${label}</option>`;
    }).join("");
    return opts;
  }

  function fieldHtml(f) {
    const cls = f.half ? "field" : "field";
    let control;
    if (f.type === "textarea") {
      control = `<textarea class="input" name="${f.name}" rows="2"></textarea>`;
    } else if (f.type === "select") {
      control = `<select class="select" name="${f.name}">${f.options.map((o) => `<option value="${o}">${o}</option>`).join("")}</select>`;
    } else if (f.type === "fk") {
      control = `<select class="select" name="${f.name}">${fkOptions(f.source, f.allowBlank)}</select>`;
    } else {
      const step = f.step ? ` step="${f.step}"` : "";
      control = `<input class="input" name="${f.name}" type="${f.type || "text"}"${step} />`;
    }
    return `<div class="${cls}"><label for="${f.name}">${esc(f.label)}</label>${control}<div class="err" data-err="${f.name}"></div></div>`;
  }

  function openModal(row) {
    const cfg = RESOURCES[activeTab];
    editingId = row ? row.id : null;
    $("#modal-title").textContent = (row ? "Edit " : "New ") + cfg.label;
    $("#modal-sub").textContent = row ? "Update this record." : "Create a new record.";
    const fields = cfg.fields;
    // group halves into rows of two
    let html = "", buffer = [];
    const flush = () => { if (buffer.length) { html += `<div class="grid-2">${buffer.join("")}</div>`; buffer = []; } };
    fields.forEach((f) => {
      if (f.half) { buffer.push(fieldHtml(f)); if (buffer.length === 2) flush(); }
      else { flush(); html += fieldHtml(f); }
    });
    flush();
    $("#form-fields").innerHTML = html;
    // populate values
    fields.forEach((f) => {
      const el = form.elements[f.name];
      if (!el) return;
      let val = row ? row[f.name] : (f.default != null ? f.default : "");
      if (val == null) val = "";
      el.value = val;
    });
    modalBack.hidden = false;
    const first = form.querySelector("input,select,textarea");
    if (first) first.focus();
  }

  function closeModal() { modalBack.hidden = true; editingId = null; }

  function clearErrors() {
    form.querySelectorAll("[data-err]").forEach((e) => (e.textContent = ""));
  }
  function showErrors(body) {
    if (!body || typeof body !== "object") return;
    Object.keys(body).forEach((k) => {
      const slot = form.querySelector(`[data-err="${k}"]`);
      const msg = Array.isArray(body[k]) ? body[k].join(" ") : body[k];
      if (slot) slot.textContent = msg;
      else toast(k + ": " + msg, { variant: "error" });
    });
  }

  async function submitForm(ev) {
    ev.preventDefault();
    clearErrors();
    const cfg = RESOURCES[activeTab];
    const payload = {};
    cfg.fields.forEach((f) => {
      const el = form.elements[f.name];
      if (!el) return;
      let v = el.value;
      if (v === "") { v = null; }
      else if (f.type === "number") { v = Number(v); }
      payload[f.name] = v;
    });
    const saveBtn = $("#modal-save");
    saveBtn.disabled = true;
    const isEdit = editingId != null;
    const url = cfg.endpoint + (isEdit ? editingId + "/" : "");
    try {
      await api(url, {
        method: isEdit ? "PATCH" : "POST",
        headers: csrfHeaders(),
        body: JSON.stringify(payload),
      });
      closeModal();
      toast(`${cfg.label} ${isEdit ? "updated" : "created"}.`, { variant: "success" });
      await refreshLookups();
      await load();
    } catch (e) {
      if (e.status === 400 && e.body) showErrors(e.body);
      else toast("Save failed: " + e.message, { variant: "error" });
    } finally {
      saveBtn.disabled = false;
    }
  }

  // ---- Wiring -------------------------------------------------------------
  function setManageVisibility() {
    document.querySelectorAll("[data-manage-only]").forEach((el) => {
      el.hidden = !CAN_MANAGE || showTrash;
    });
  }

  function init() {
    // tabs
    document.querySelectorAll(".tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        document.querySelectorAll(".tab").forEach((t) => t.classList.remove("active"));
        tab.classList.add("active");
        activeTab = tab.dataset.tab;
        $("#search").value = ""; searchTerm = "";
        load();
      });
    });
    // search (debounced)
    $("#search").addEventListener("input", (e) => {
      clearTimeout(searchTimer);
      searchTimer = setTimeout(() => { searchTerm = e.target.value.trim(); load(); }, 250);
    });
    // trash toggle
    $("#show-trash").addEventListener("change", (e) => {
      showTrash = e.target.checked;
      setManageVisibility();
      load();
    });
    // new
    $("#btn-new").addEventListener("click", () => openModal(null));
    // modal
    $("#modal-cancel").addEventListener("click", closeModal);
    modalBack.addEventListener("click", (e) => { if (e.target === modalBack) closeModal(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !modalBack.hidden) closeModal(); });
    form.addEventListener("submit", submitForm);

    setManageVisibility();
    refreshLookups().then(load);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init);
  else init();
})();
