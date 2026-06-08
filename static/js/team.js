/* Groundskeeper™, team management (vanilla JS).
 * Loads assignable roles from /api/reference/roles/ and the org's members from
 * /api/auth/users/, then POSTs new members to the same endpoint. Session-auth
 * + CSRF, matches profile.js / org_settings.js.
 */
(function () {
  "use strict";

  const $ = (sel) => document.querySelector(sel);

  function getCookie(name) {
    const m = document.cookie.match("(^|;)\\s*" + name + "\\s*=\\s*([^;]+)");
    return m ? decodeURIComponent(m.pop()) : "";
  }
  function csrfHeaders() {
    return {
      "X-CSRFToken": getCookie("csrftoken"),
      "Content-Type": "application/json",
    };
  }
  function flattenErr(body) {
    if (!body || typeof body !== "object") return "";
    if (body.detail) return body.detail;
    return Object.entries(body)
      .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(" ") : v}`)
      .join("\n");
  }
  async function api(url, opts) {
    const res = await fetch(
      url,
      Object.assign({ credentials: "same-origin" }, opts)
    );
    if (res.status === 204) return null;
    let body = null;
    try {
      body = await res.json();
    } catch (e) {
      /* no body */
    }
    if (!res.ok) {
      const err = new Error(flattenErr(body) || res.statusText);
      err.status = res.status;
      throw err;
    }
    return body;
  }
  function toast(msg, kind) {
    if (window.gkToast) return window.gkToast(msg, kind);
  }
  function esc(s) {
    const d = document.createElement("div");
    d.textContent = s == null ? "" : String(s);
    return d.innerHTML;
  }

  // ---- Roles --------------------------------------------------------------
  async function loadRoles() {
    const select = $("#role");
    try {
      const data = await api("/api/reference/roles/?is_active=true", {
        method: "GET",
      });
      const roles = Array.isArray(data) ? data : data.results || [];
      roles.sort((a, b) => (a.sort_order || 0) - (b.sort_order || 0));
      select.innerHTML = '<option value="">Select a role…</option>';
      roles.forEach((r) => {
        const opt = document.createElement("option");
        opt.value = r.slug;
        opt.textContent = r.name || r.slug;
        select.appendChild(opt);
      });
    } catch (err) {
      select.innerHTML = '<option value="">Couldn\'t load roles</option>';
    }
  }

  // ---- Member list --------------------------------------------------------
  function renderMembers(users) {
    const list = $("#team-list");
    if (!users || users.length === 0) {
      list.innerHTML =
        '<p class="muted" id="team-list-empty">No members yet.</p>';
      return;
    }
    const rows = users
      .map((u) => {
        const badge = u.is_active
          ? '<span class="team-badge active">Active</span>'
          : '<span class="team-badge inactive">Disabled</span>';
        const role = u.role_name || u.role || "—";
        const phone = u.phone
          ? `<span class="team-cell-sub">${esc(u.phone)}</span>`
          : "";
        return `
        <li class="team-row">
          <div class="team-cell-main">
            <span class="team-name">${esc(u.full_name)}</span>
            <span class="team-cell-sub">${esc(u.email)}</span>
            ${phone}
          </div>
          <div class="team-cell-meta">
            <span class="team-role">${esc(role)}</span>
            ${badge}
          </div>
        </li>`;
      })
      .join("");
    list.innerHTML = `<ul class="team-rows">${rows}</ul>`;
  }

  async function loadMembers() {
    try {
      const data = await api("/api/auth/users/", { method: "GET" });
      renderMembers(Array.isArray(data) ? data : data.results || []);
    } catch (err) {
      $("#team-list").innerHTML =
        '<p class="muted">Couldn\'t load members.</p>';
    }
  }

  // ---- Add member ---------------------------------------------------------
  const form = $("#team-add-form");
  if (form) {
    form.addEventListener("submit", async function (e) {
      e.preventDefault();
      const errEl = $("#team-add-error");
      const btn = $("#team-add-save");
      errEl.textContent = "";
      btn.disabled = true;
      const payload = {
        first_name: $("#first_name").value.trim(),
        last_name: $("#last_name").value.trim(),
        email: $("#email").value.trim(),
        phone: $("#phone").value.trim(),
        title: $("#title").value.trim(),
        role: $("#role").value,
        password: $("#password").value,
      };
      try {
        await api("/api/auth/users/", {
          method: "POST",
          headers: csrfHeaders(),
          body: JSON.stringify(payload),
        });
        toast("Member added.", "success");
        form.reset();
        await loadMembers();
      } catch (err) {
        errEl.textContent = err.message || "Couldn't add the member.";
        toast("Couldn't add the member.", "error");
      } finally {
        btn.disabled = false;
      }
    });
  }

  loadRoles();
  loadMembers();
})();
