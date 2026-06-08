/* Groundskeeper™, AI Keys & BYOK settings UI (Step 13)
 * Vanilla JS client over the DRF /api/ai-keys/ endpoints.
 * Add / validate / remove provider keys (personal or org-level), an access
 * banner that surfaces Enterprise key-enforcement state and the BYOK discount,
 * masked display, soft-delete + undo, and loading/empty/error states.
 */
(function () {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);
  const app = $("#ai-app");
  const CAN_MANAGE_ORG = app && app.dataset.canManageOrg === "1";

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
      const err = new Error((body && (body.detail || flattenErr(body))) || res.statusText);
      err.status = res.status; err.body = body;
      throw err;
    }
    return body;
  }
  function flattenErr(body) {
    if (!body || typeof body !== "object") return "";
    return Object.entries(body)
      .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(" ") : v}`)
      .join("\n");
  }

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (m) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  const fmtDateTime = (s) => (s ? new Date(s).toLocaleString() : "");

  // ---- Toasts -------------------------------------------------------------
  const toastStack = $("#toast-stack");
  function toast(msg, kind, actionLabel, onAction) {
    const el = document.createElement("div");
    el.className = "toast" + (kind ? " " + kind : "");
    el.innerHTML = `<span>${esc(msg)}</span>`;
    if (actionLabel) {
      const b = document.createElement("button");
      b.className = "toast-action";
      b.textContent = actionLabel;
      b.addEventListener("click", () => { onAction && onAction(); el.remove(); });
      el.appendChild(b);
    }
    toastStack.appendChild(el);
    setTimeout(() => el.remove(), actionLabel ? 7000 : 3500);
  }

  // ---- Status / enforcement banner ----------------------------------------
  async function loadStatus() {
    const box = $("#ai-status");
    try {
      const s = await api("/api/ai-keys/status/");
      renderStatus(box, s);
    } catch (e) {
      box.className = "ai-status state-panel sm error";
      box.innerHTML = `<p>Couldn't load AI status.</p>`;
    }
  }
  function renderStatus(box, s) {
    let tone = s.enabled ? "ok" : "warn";
    let lines = [];
    const sourceLabel = {
      user_byok: "your personal key",
      org_byok: "an organization key",
      platform: "the platform key",
      none: "—",
    }[s.key_source] || s.key_source;

    if (s.is_enterprise && !s.org_has_valid_key) {
      tone = "block";
      lines.push(
        `<strong>Enterprise AI is disabled.</strong> A valid organization-level AI key is required, there is no platform-key fallback for Enterprise.`
      );
      if (s.can_manage_org_key) {
        lines.push(`Add an <em>Organization</em>-scoped key below to enable AI for everyone in your tenant.`);
      } else {
        lines.push(`Ask an organization admin to add an organization-level key.`);
      }
    } else if (s.enabled) {
      lines.push(`<strong>AI is enabled</strong>, requests are served by ${esc(sourceLabel)}.`);
    } else {
      lines.push(`<strong>AI is currently unavailable.</strong> ${esc(s.reason || "")}`);
    }

    if (s.byok_discount_active) {
      lines.push(`<span class="ai-badge ok">BYOK discount active</span>`);
    } else if (s.org_has_valid_byok) {
      lines.push(`<span class="ai-badge">BYOK key present</span>`);
    }
    lines.push(`<span class="muted">Plan: ${esc(String(s.plan_tier || "").toUpperCase())}</span>`);

    box.className = "ai-status state-panel sm tone-" + tone;
    box.innerHTML = `<div class="ai-status-body">${lines.map((l) => `<p>${l}</p>`).join("")}</div>`;
  }

  // ---- Key list -----------------------------------------------------------
  function setView(which) {
    ["ai-loading", "ai-error", "ai-empty", "ai-list"].forEach((id) => {
      const el = $("#" + id);
      if (el) el.hidden = id !== which;
    });
  }
  function validationBadge(k) {
    if (k.validation_state === "valid") return `<span class="ai-badge ok">Valid</span>`;
    if (k.validation_state === "invalid") return `<span class="ai-badge bad">Invalid</span>`;
    return `<span class="ai-badge">Not validated</span>`;
  }
  function keyCard(k) {
    const scope = k.scope === "organization" ? "Organization" : "Personal";
    const owner = k.scope === "organization"
      ? "Whole tenant"
      : (k.is_mine ? "You" : esc(k.user_email || "Member"));
    const canEdit = k.scope === "organization" ? CAN_MANAGE_ORG : (k.is_mine || CAN_MANAGE_ORG);
    const err = k.validation_state === "invalid" && k.validation_error
      ? `<p class="ai-key-err">${esc(k.validation_error)}</p>` : "";
    return `
      <div class="ai-key-card" data-id="${k.id}">
        <div class="ai-key-main">
          <div class="ai-key-row1">
            <span class="ai-key-label">${esc(k.label || "Gemini key")}</span>
            <span class="ai-key-scope">${scope}</span>
            ${validationBadge(k)}
          </div>
          <div class="ai-key-row2">
            <code class="ai-key-mask">${esc(k.masked_display)}</code>
            <span class="muted">${esc(k.provider)}</span>
            <span class="muted">· ${owner}</span>
            ${k.last_validated_at ? `<span class="muted">· checked ${esc(fmtDateTime(k.last_validated_at))}</span>` : ""}
          </div>
          ${err}
        </div>
        <div class="ai-key-actions">
          <button type="button" class="btn-ghost btn-xs" data-act="validate" ${canEdit ? "" : "disabled"}>Validate</button>
          <button type="button" class="btn-ghost btn-xs danger" data-act="delete" ${canEdit ? "" : "disabled"}>Remove</button>
        </div>
      </div>`;
  }
  async function loadKeys() {
    setView("ai-loading");
    try {
      const data = await api("/api/ai-keys/?ordering=-created_at&page_size=200");
      const keys = data.results || data || [];
      if (!keys.length) { setView("ai-empty"); return; }
      $("#ai-list").innerHTML = keys.map(keyCard).join("");
      setView("ai-list");
    } catch (e) {
      setView("ai-error");
    }
  }

  // ---- Row actions --------------------------------------------------------
  document.addEventListener("click", async (ev) => {
    const btn = ev.target.closest("[data-act]");
    if (!btn) return;
    const card = btn.closest(".ai-key-card");
    if (!card) return;
    const id = card.dataset.id;
    const act = btn.dataset.act;

    if (act === "validate") {
      btn.disabled = true; btn.textContent = "Validating…";
      try {
        const r = await api(`/api/ai-keys/${id}/validate/`, { method: "POST", headers: csrfHeaders() });
        toast(r.valid ? "Key is valid." : ("Key invalid: " + (r.error || "rejected")),
          r.valid ? "ok" : "error");
      } catch (e) {
        toast(e.message || "Validation failed.", "error");
      }
      await Promise.all([loadKeys(), loadStatus()]);
    } else if (act === "delete") {
      if (!confirm("Remove this AI key?")) return;
      try {
        await api(`/api/ai-keys/${id}/`, { method: "DELETE", headers: csrfHeaders() });
        toast("Key removed.", "ok", "Undo", async () => {
          try {
            await api(`/api/ai-keys/${id}/restore/`, { method: "POST", headers: csrfHeaders() });
            await Promise.all([loadKeys(), loadStatus()]);
            toast("Key restored.", "ok");
          } catch (e) { toast("Couldn't restore key.", "error"); }
        });
        await Promise.all([loadKeys(), loadStatus()]);
      } catch (e) {
        toast(e.message || "Couldn't remove key.", "error");
      }
    }
  });

  // ---- Modal --------------------------------------------------------------
  const modal = $("#key-modal");
  const form = $("#key-form");
  const scopeField = $("#scope-field");
  const scopeSelect = form.scope;
  const scopeHint = $("#scope-hint");

  function openModal() {
    form.reset();
    $("#key-form-error").hidden = true;
    // Org-scope option is admin-only.
    if (!CAN_MANAGE_ORG) {
      scopeSelect.value = "user";
      scopeField.style.display = "none";
    } else {
      scopeField.style.display = "";
    }
    updateScopeHint();
    modal.hidden = false;
    setTimeout(() => form.label.focus(), 30);
  }
  function closeModal() { modal.hidden = true; }
  function updateScopeHint() {
    scopeHint.textContent = scopeSelect.value === "organization"
      ? "Org keys enable AI for the whole tenant (required for Enterprise)."
      : "A personal key powers your AI requests and unlocks the monthly discount.";
  }
  scopeSelect.addEventListener("change", updateScopeHint);

  $("#btn-add-key").addEventListener("click", openModal);
  $("#btn-close-modal").addEventListener("click", closeModal);
  $("#btn-cancel").addEventListener("click", closeModal);
  modal.addEventListener("click", (e) => { if (e.target === modal) closeModal(); });

  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const errBox = $("#key-form-error");
    errBox.hidden = true;
    const saveBtn = $("#btn-save-key");
    const payload = {
      provider: form.provider.value,
      scope: form.scope.value,
      label: form.label.value.trim(),
      api_key: form.api_key.value,
    };
    saveBtn.disabled = true; saveBtn.textContent = "Saving…";
    try {
      const created = await api("/api/ai-keys/", {
        method: "POST", headers: csrfHeaders(), body: JSON.stringify(payload),
      });
      // Auto-validate the freshly added key.
      try {
        const r = await api(`/api/ai-keys/${created.id}/validate/`, {
          method: "POST", headers: csrfHeaders(),
        });
        toast(r.valid ? "Key added & validated." : ("Key added, but validation failed: " + (r.error || "rejected")),
          r.valid ? "ok" : "error");
      } catch (e) {
        toast("Key added (validation skipped).", "ok");
      }
      closeModal();
      await Promise.all([loadKeys(), loadStatus()]);
    } catch (e) {
      errBox.textContent = e.message || "Couldn't save the key.";
      errBox.hidden = false;
    } finally {
      saveBtn.disabled = false; saveBtn.textContent = "Save & validate";
    }
  });

  $("#btn-retry").addEventListener("click", loadKeys);

  // ---- Boot ---------------------------------------------------------------
  loadStatus();
  loadKeys();
})();
