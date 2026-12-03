/* Groundskeeper™, Accounting & Move-Out backup UI (Step 10)
 * Vanilla JS client over the DRF /api/ accounting endpoints.
 * Tabs (expenses / invoices / move-out files), search + status filter,
 * loading/empty/error states, create/edit modals with nested line items,
 * soft delete + undo, approve/finalize/record-payment, and QB/Xero export.
 */
(function () {
  "use strict";

  const CAN_MANAGE = !!window.GK_CAN_MANAGE;
  const CAN_APPROVE = !!window.GK_CAN_APPROVE;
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
  const dollarsToCents = (v) => (v === "" || v == null ? null : Math.round(parseFloat(v) * 100));
  const centsToDollars = (c) => (c == null ? "" : (c / 100).toFixed(2));

  function chip(detail, fallbackName) {
    const name = detail ? detail.name : fallbackName;
    if (!name) return "—";
    const color = (detail && detail.color) || "var(--muted)";
    return `<span class="wo-chip" style="--chip:${esc(color)}">${esc(name)}</span>`;
  }
  function statusBadge(text) {
    const map = {
      draft: "#9ca3af", submitted: "#3b82f6", approved: "#10b981",
      rejected: "#ef4444", paid: "#10b981", in_review: "#f59e0b",
      finalized: "#10b981", refunded: "#6366f1",
    };
    return `<span class="wo-chip" style="--chip:${map[text] || "#9ca3af"}">${esc(text)}</span>`;
  }

  // ---- Reference + FK caches ----------------------------------------------
  let REF = { expense_category: [], invoice_status: [] };
  let PROPERTIES = [], UNITS = [], WORKORDERS = [], USERS = [];

  async function loadRefs() {
    const [cats, statuses] = await Promise.all([
      api("/api/reference/expense-categories/?ordering=sort_order&page_size=200"),
      api("/api/reference/invoice-statuses/?ordering=sort_order&page_size=200"),
    ]);
    REF.expense_category = cats.results || cats;
    REF.invoice_status = statuses.results || statuses;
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
  async function loadUsers() {
    try {
      const data = await api("/api/auth/org-users/");
      USERS = data.results || data || [];
    } catch (e) { USERS = []; }
  }

  // ---- Resource definitions -----------------------------------------------
  const RESOURCES = {
    expenses: {
      label: "Expense", endpoint: "/api/expenses/", statusFilter: "text",
      statusOptions: ["draft", "submitted", "approved", "rejected", "paid"],
      columns: [
        { key: "number", title: "#" },
        { key: "title", title: "Title" },
        { key: "property_label", title: "Property" },
        { key: "category_name", title: "Category", render: (r) => esc(r.category_name || "—") },
        { key: "vendor_label", title: "Vendor", render: (r) => esc(r.vendor_label || "—") },
        { key: "total_cents", title: "Total", render: (r) => money(r.total_cents) },
        { key: "incurred_on", title: "Date", render: (r) => fmtDate(r.incurred_on) },
        { key: "status", title: "Status", render: (r) => statusBadge(r.status) },
        { key: "docs", title: "Docs", render: (r) => docCount(r) },
      ],
      fields: () => [
        { name: "title", label: "Title *", required: true },
        { name: "property", label: "Property *", type: "fk", source: "properties", required: true },
        { name: "unit", label: "Unit (optional)", type: "fk", source: "units", allowBlank: true, half: true },
        { name: "category", label: "Category", type: "ref", source: "expense_category", allowBlank: true, half: true },
        { name: "vendor_name", label: "Vendor name", half: true },
        { name: "work_order", label: "Work order", type: "fk", source: "workorders", allowBlank: true, half: true },
        { name: "amount_cents", label: "Amount ($)", type: "money", half: true },
        { name: "tax_cents", label: "Tax ($)", type: "money", half: true },
        { name: "incurred_on", label: "Incurred on *", type: "date", required: true, half: true },
        { name: "payment_method", label: "Payment method", type: "select", options: ["", "card", "cash", "check", "ach", "other"], half: true },
        { name: "payment_reference", label: "Payment reference", half: true },
        { name: "status", label: "Status", type: "select", options: ["draft", "submitted", "approved", "rejected", "paid"], half: true },
        { name: "description", label: "Description", type: "textarea" },
        { name: "notes", label: "Notes", type: "textarea" },
      ],
      rowActions: (r) => {
        let a = `<button type="button" class="btn-ghost btn-xs" data-export="${r.id}">Export</button>`;
        if (CAN_APPROVE && r.status !== "approved")
          a += `<button type="button" class="btn-ghost btn-xs" data-approve="${r.id}">Approve</button>`;
        return a;
      },
    },
    invoices: {
      label: "Invoice", endpoint: "/api/invoices/", statusFilter: "ref",
      columns: [
        { key: "number", title: "#" },
        { key: "bill_to_name", title: "Bill to", render: (r) => esc(r.bill_to_name || "—") },
        { key: "property_label", title: "Property" },
        { key: "status", title: "Status", render: (r) => chip(r.status_detail) },
        { key: "issue_date", title: "Issued", render: (r) => fmtDate(r.issue_date) },
        { key: "due_date", title: "Due", render: (r) => fmtDate(r.due_date) },
        { key: "total_cents", title: "Total", render: (r) => money(r.total_cents) },
        { key: "balance_due_cents", title: "Balance", render: (r) => money(r.balance_due_cents) },
        { key: "docs", title: "Docs", render: (r) => docCount(r) },
      ],
      fields: () => [
        { name: "bill_to_name", label: "Bill to", half: true },
        { name: "bill_to_email", label: "Bill-to email", type: "email", half: true },
        { name: "property", label: "Property *", type: "fk", source: "properties", required: true },
        { name: "unit", label: "Unit (optional)", type: "fk", source: "units", allowBlank: true, half: true },
        { name: "status", label: "Status", type: "ref", source: "invoice_status", allowBlank: true, half: true },
        { name: "issue_date", label: "Issue date *", type: "date", required: true, half: true },
        { name: "due_date", label: "Due date", type: "date", half: true },
        { name: "tax_cents", label: "Tax ($)", type: "money", half: true },
        { name: "bill_to_address", label: "Bill-to address", type: "textarea" },
        { name: "memo", label: "Memo", type: "textarea" },
        {
          name: "line_items", label: "Line items", type: "lines",
          cols: [
            { name: "description", label: "Description", type: "text" },
            { name: "quantity", label: "Qty", type: "number", width: "70px", default: 1 },
            { name: "unit_price_cents", label: "Unit price ($)", type: "money", width: "120px" },
          ],
        },
      ],
      rowActions: (r) => {
        let a = `<button type="button" class="btn-ghost btn-xs" data-export="${r.id}">Export</button>`;
        if (CAN_APPROVE && r.balance_due_cents > 0)
          a += `<button type="button" class="btn-ghost btn-xs" data-pay="${r.id}">Record payment</button>`;
        return a;
      },
    },
    "move-outs": {
      label: "Move-out file", endpoint: "/api/move-outs/", statusFilter: "text",
      statusOptions: ["draft", "in_review", "finalized", "refunded"],
      columns: [
        { key: "number", title: "#" },
        { key: "tenant_name", title: "Tenant" },
        { key: "property_label", title: "Property" },
        { key: "unit_number", title: "Unit", render: (r) => esc(r.unit_number || "—") },
        { key: "move_out_date", title: "Move-out", render: (r) => fmtDate(r.move_out_date) },
        { key: "deposit_held_cents", title: "Deposit", render: (r) => money(r.deposit_held_cents) },
        { key: "amount_refunded_cents", title: "Refund", render: (r) => money(r.amount_refunded_cents) },
        { key: "status", title: "Status", render: (r) => statusBadge(r.status) },
        { key: "docs", title: "Scan", render: (r) => docCount(r) },
      ],
      fields: () => [
        { name: "tenant_name", label: "Tenant name *", required: true, half: true },
        { name: "property", label: "Property *", type: "fk", source: "properties", required: true, half: true },
        { name: "unit", label: "Unit", type: "fk", source: "units", allowBlank: true, half: true },
        { name: "status", label: "Status", type: "select", options: ["draft", "in_review", "finalized", "refunded"], half: true },
        { name: "move_in_date", label: "Move-in date", type: "date", half: true },
        { name: "move_out_date", label: "Move-out date *", type: "date", required: true, half: true },
        { name: "inspection_date", label: "Inspection date", type: "date", half: true },
        { name: "deposit_held_cents", label: "Deposit held ($)", type: "money", half: true },
        { name: "forwarding_address", label: "Forwarding address", type: "textarea" },
        { name: "forwarding_email", label: "Forwarding email", type: "email", half: true },
        { name: "forwarding_phone", label: "Forwarding phone", half: true },
        { name: "summary", label: "Summary (searchable)", type: "textarea" },
        { name: "notes", label: "Notes", type: "textarea" },
        {
          name: "disposition_lines", label: "Deposit disposition", type: "lines",
          cols: [
            { name: "description", label: "Description", type: "text" },
            { name: "kind", label: "Kind", type: "select", options: ["deduction", "charge"], width: "120px" },
            { name: "amount_cents", label: "Amount ($)", type: "money", width: "120px" },
          ],
        },
      ],
      rowActions: (r) => {
        if (CAN_APPROVE && r.status !== "finalized")
          return `<button type="button" class="btn-ghost btn-xs" data-finalize="${r.id}">Finalize</button>`;
        return "";
      },
    },
  };

  function docCount(r) {
    const n = (r.attachments ? r.attachments.length : 0) + (r.primary_document ? 0 : 0);
    const total = (r.attachments ? r.attachments.length : 0);
    const badge = r.primary_document_detail ? "📎" : "";
    return total ? `${badge}${total}` : (badge || "—");
  }

  // ---- State --------------------------------------------------------------
  let currentTab = "expenses";
  const panel = $("#panel");
  function setState(html) { panel.innerHTML = html; }
  function loading() { setState('<div class="state-panel"><div class="spinner"></div><p>Loading…</p></div>'); }
  function emptyState(msg) { setState(`<div class="state-panel"><p>${esc(msg)}</p></div>`); }
  function errorState(msg, retry) {
    setState(`<div class="state-panel error"><p>${esc(msg)}</p><button class="btn-ghost" id="retry">Retry</button></div>`);
    const r = $("#retry"); if (r) r.onclick = retry;
  }

  function refreshStatusFilter() {
    const sel = $("#filter-status");
    const res = RESOURCES[currentTab];
    if (res.statusFilter === "ref") {
      sel.innerHTML = '<option value="">All statuses</option>' +
        REF.invoice_status.map((s) => `<option value="${s.id}">${esc(s.name)}</option>`).join("");
    } else {
      sel.innerHTML = '<option value="">All statuses</option>' +
        (res.statusOptions || []).map((s) => `<option value="${s}">${esc(s)}</option>`).join("");
    }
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
    const head = res.columns.map((c) => `<th>${esc(c.title)}</th>`).join("") + "<th></th>";
    const body = rows.map((r) => {
      const cells = res.columns.map((c) => `<td>${c.render ? c.render(r) : esc(r[c.key])}</td>`).join("");
      let actions = "";
      if (res.rowActions && !r.is_deleted) actions += res.rowActions(r);
      if (CAN_MANAGE) {
        if (r.is_deleted) {
          actions += `<button type="button" class="btn-ghost btn-xs" data-restore="${r.id}">Restore</button>`;
        } else {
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
    panel.querySelectorAll("[data-export]").forEach((b) => b.onclick = () => openExport(res, b.dataset.export));
    panel.querySelectorAll("[data-approve]").forEach((b) => b.onclick = () => approveExpense(b.dataset.approve));
    panel.querySelectorAll("[data-pay]").forEach((b) => b.onclick = () => recordPayment(b.dataset.pay));
    panel.querySelectorAll("[data-finalize]").forEach((b) => b.onclick = () => finalizeMoveOut(b.dataset.finalize));
  }

  // ---- Modal --------------------------------------------------------------
  const modalBack = $("#modal-back");
  const form = $("#form");
  let editing = null;

  function fkOptions(source, v) {
    const items = source === "properties" ? PROPERTIES : source === "units" ? UNITS : WORKORDERS;
    return items.map((i) => {
      let label;
      if (source === "properties") label = `#${i.property_number}, ${i.name}`;
      else if (source === "units") label = `${i.property_number} / ${i.unit_number}`;
      else label = `${i.number}, ${i.title}`;
      return `<option value="${i.id}" ${i.id === v ? "selected" : ""}>${esc(label)}</option>`;
    }).join("");
  }

  function fieldControl(f, val) {
    const id = "f_" + f.name;
    const v = val == null ? (f.default != null ? f.default : "") : val;
    if (f.type === "textarea")
      return `<textarea id="${id}" name="${f.name}" class="input">${esc(v)}</textarea>`;
    if (f.type === "checkbox")
      return `<input id="${id}" name="${f.name}" type="checkbox" ${v ? "checked" : ""} />`;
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
    if (f.type === "money") {
      const dv = v === "" || v == null ? "" : centsToDollars(v);
      return `<input id="${id}" name="${f.name}" type="number" step="0.01" min="0" class="input" value="${esc(dv)}" />`;
    }
    if (f.type === "lines") return `<div id="${id}" data-lines="${f.name}"></div>`;
    return `<input id="${id}" name="${f.name}" type="${f.type || "text"}" class="input" value="${esc(v)}" />`;
  }

  // Nested line-item editor -------------------------------------------------
  function renderLines(field, rows) {
    const host = $("#f_" + field.name);
    if (!host) return;
    host.innerHTML = "";
    const list = document.createElement("div");
    list.className = "acct-lines";
    host.appendChild(list);
    (rows || []).forEach((row) => addLineRow(field, list, row));
    const add = document.createElement("button");
    add.type = "button"; add.className = "btn-ghost btn-xs"; add.textContent = "+ Add line";
    add.onclick = () => addLineRow(field, list, {});
    host.appendChild(add);
  }
  function addLineRow(field, list, row) {
    const wrap = document.createElement("div");
    wrap.className = "acct-line-row";
    wrap.innerHTML = field.cols.map((c) => {
      const cv = row[c.name];
      if (c.type === "select") {
        const opts = c.options.map((o) => `<option value="${o}" ${o === cv ? "selected" : ""}>${esc(o)}</option>`).join("");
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
        else if (c.type === "number") obj[c.name] = v === "" ? 0 : Number(v);
        else obj[c.name] = v;
      });
      return obj;
    }).filter((o) => (o.description || "").trim() !== "");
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
      const el = $("#f_" + f.name);
      if (!el) return;
      if (f.type === "checkbox") { payload[f.name] = el.checked; return; }
      let v = el.value;
      if (v === "" && !f.required) {
        if (["fk", "ref", "date", "number"].includes(f.type)) v = null;
        else if (f.type === "money") v = 0;
        payload[f.name] = v;
        return;
      }
      if (f.type === "money") v = dollarsToCents(v);
      else if (f.type === "number") v = Number(v);
      payload[f.name] = v;
    });
    panel.querySelectorAll(".field-err").forEach((s) => s.textContent = "");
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
  async function approveExpense(id) {
    try {
      await api("/api/expenses/" + id + "/approve/", { method: "POST", headers: csrfHeaders() });
      toast("Expense approved", "ok");
      loadList();
    } catch (e) { toast(e.message || "Approve failed.", "error"); }
  }
  async function recordPayment(id) {
    const amount = window.prompt("Payment amount ($):", "");
    if (amount == null || amount === "") return;
    try {
      await api("/api/invoices/" + id + "/record-payment/", {
        method: "POST", headers: csrfHeaders(),
        body: JSON.stringify({ amount_cents: dollarsToCents(amount) }),
      });
      toast("Payment recorded", "ok");
      loadList();
    } catch (e) { toast(e.message || "Payment failed.", "error"); }
  }
  async function finalizeMoveOut(id) {
    try {
      await api("/api/move-outs/" + id + "/finalize/", { method: "POST", headers: csrfHeaders() });
      toast("Move-out file finalized", "ok");
      loadList();
    } catch (e) { toast(e.message || "Finalize failed.", "error"); }
  }

  // ---- Export viewer ------------------------------------------------------
  const exportBack = $("#export-back");
  async function openExport(res, id) {
    const fetchAndShow = async (target) => {
      try {
        const data = await api(res.endpoint + id + "/export/?target=" + target);
        $("#export-json").textContent = JSON.stringify(data, null, 2);
      } catch (e) { $("#export-json").textContent = e.message || "Export failed."; }
    };
    $("#export-sub").innerHTML =
      '<button type="button" class="btn-ghost btn-xs" data-target="quickbooks">QuickBooks</button> ' +
      '<button type="button" class="btn-ghost btn-xs" data-target="xero">Xero</button>';
    exportBack.querySelectorAll("[data-target]").forEach((b) => b.onclick = () => fetchAndShow(b.dataset.target));
    await fetchAndShow("quickbooks");
    exportBack.hidden = false;
  }
  $("#export-close").onclick = () => { exportBack.hidden = true; };
  exportBack.onclick = (e) => { if (e.target === exportBack) exportBack.hidden = true; };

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
    $("#search").value = "";
    refreshStatusFilter();
    loadList();
  }
  document.querySelectorAll(".tab").forEach((t) => t.onclick = () => switchTab(t.dataset.tab));
  let searchTimer;
  $("#search").oninput = () => { clearTimeout(searchTimer); searchTimer = setTimeout(loadList, 250); };
  $("#filter-status").onchange = loadList;
  $("#show-trash").onchange = loadList;
  $("#modal-cancel").onclick = closeModal;
  modalBack.onclick = (e) => { if (e.target === modalBack) closeModal(); };
  const btnNew = $("#btn-new");
  if (CAN_MANAGE && btnNew) btnNew.onclick = () => openModal(RESOURCES[currentTab]);

  // ---- Init ---------------------------------------------------------------
  (async function init() {
    loading();
    try {
      await Promise.all([loadRefs(), loadProps(), loadUnits(), loadWorkOrders(), loadUsers()]);
      if (CAN_MANAGE && btnNew) btnNew.hidden = false;
      refreshStatusFilter();
      loadList();
    } catch (e) {
      errorState("Could not initialize. " + (e.message || ""), init);
    }
  })();
})();
