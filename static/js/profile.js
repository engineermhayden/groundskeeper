/* Groundskeeper™, profile + password self-service (vanilla JS).
 * PATCH /api/auth/me/ for personal details, POST /api/auth/password-change/
 * for the password. Session-auth + CSRF, matches the rest of the app.
 */
(function () {
  "use strict";

  const $ = (sel) => document.querySelector(sel);

  function getCookie(name) {
    const m = document.cookie.match("(^|;)\\s*" + name + "\\s*=\\s*([^;]+)");
    return m ? decodeURIComponent(m.pop()) : "";
  }
  function csrfHeaders() {
    return { "X-CSRFToken": getCookie("csrftoken"), "Content-Type": "application/json" };
  }
  function flattenErr(body) {
    if (!body || typeof body !== "object") return "";
    if (body.detail) return body.detail;
    return Object.entries(body)
      .map(([k, v]) => `${Array.isArray(v) ? v.join(" ") : v}`)
      .join("\n");
  }
  async function api(url, opts) {
    const res = await fetch(url, Object.assign({ credentials: "same-origin" }, opts));
    if (res.status === 204) return null;
    let body = null;
    try { body = await res.json(); } catch (e) { /* no body */ }
    if (!res.ok) {
      const err = new Error(flattenErr(body) || res.statusText);
      err.status = res.status;
      throw err;
    }
    return body;
  }
  function toast(msg, kind) {
    if (window.gkToast) return window.gkToast(msg, kind);
    const stack = $("#toast-stack");
    if (!stack) return;
    const el = document.createElement("div");
    el.className = "toast" + (kind ? " " + kind : "");
    el.innerHTML = `<span class="msg"></span>`;
    el.querySelector(".msg").textContent = msg;
    stack.appendChild(el);
    setTimeout(() => el.remove(), 4000);
  }

  // ---- Personal details ---------------------------------------------------
  const profileForm = $("#profile-form");
  if (profileForm) {
    profileForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const errEl = $("#profile-error");
      const btn = $("#profile-save");
      errEl.textContent = "";
      btn.disabled = true;
      try {
        await api("/api/auth/me/", {
          method: "PATCH",
          headers: csrfHeaders(),
          body: JSON.stringify({
            first_name: $("#first_name").value.trim(),
            last_name: $("#last_name").value.trim(),
            phone: $("#phone").value.trim(),
            title: $("#title").value.trim(),
            company: $("#company").value.trim(),
          }),
        });
        toast("Profile updated.", "success");
      } catch (err) {
        errEl.textContent = err.message || "Couldn't save your profile.";
        toast("Couldn't save your profile.", "error");
      } finally {
        btn.disabled = false;
      }
    });
  }

  // ---- Change password ----------------------------------------------------
  const passwordForm = $("#password-form");
  if (passwordForm) {
    passwordForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const errEl = $("#password-error");
      const btn = $("#password-save");
      errEl.textContent = "";
      const current = $("#current_password").value;
      const next = $("#new_password").value;
      const confirm = $("#confirm_password").value;
      if (next !== confirm) {
        errEl.textContent = "The new passwords don't match.";
        return;
      }
      btn.disabled = true;
      try {
        await api("/api/auth/password-change/", {
          method: "POST",
          headers: csrfHeaders(),
          body: JSON.stringify({ current_password: current, new_password: next }),
        });
        passwordForm.reset();
        toast("Password updated.", "success");
      } catch (err) {
        errEl.textContent = err.message || "Couldn't update your password.";
        toast("Couldn't update your password.", "error");
      } finally {
        btn.disabled = false;
      }
    });
  }
})();
