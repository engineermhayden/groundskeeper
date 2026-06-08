/* Groundskeeper™, organization settings (org admins only).
 * PATCH /api/auth/organization/ to update the tenant name and brand logo.
 * Session-auth + CSRF, multipart for the logo upload. Matches profile.js.
 */
(function () {
  "use strict";

  const $ = (sel) => document.querySelector(sel);

  function getCookie(name) {
    const m = document.cookie.match("(^|;)\\s*" + name + "\\s*=\\s*([^;]+)");
    return m ? decodeURIComponent(m.pop()) : "";
  }
  function toast(msg, kind) {
    if (window.gkToast) return window.gkToast(msg, kind);
  }
  function flattenErr(body) {
    if (!body || typeof body !== "object") return "";
    if (body.detail) return body.detail;
    return Object.entries(body)
      .map(([, v]) => `${Array.isArray(v) ? v.join(" ") : v}`)
      .join("\n");
  }
  async function patchOrg(payload, isMultipart) {
    const opts = {
      method: "PATCH",
      credentials: "same-origin",
      headers: { "X-CSRFToken": getCookie("csrftoken") },
      body: payload,
    };
    if (!isMultipart) opts.headers["Content-Type"] = "application/json";
    const res = await fetch("/api/auth/organization/", opts);
    let body = null;
    try { body = await res.json(); } catch (e) { /* no body */ }
    if (!res.ok) {
      const err = new Error(flattenErr(body) || res.statusText);
      err.status = res.status;
      throw err;
    }
    return body;
  }

  function applyLogo(url) {
    const frame = $("#org-logo-frame");
    if (!frame) return;
    let img = $("#org-logo-img");
    const empty = $("#org-logo-empty");
    if (url) {
      if (empty) empty.remove();
      if (!img) {
        img = document.createElement("img");
        img.id = "org-logo-img";
        frame.appendChild(img);
      }
      img.src = url;
      img.alt = "Organization logo";
    } else if (img) {
      img.remove();
    }
  }

  // ---- Name ---------------------------------------------------------------
  const nameForm = $("#org-name-form");
  if (nameForm) {
    nameForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const errEl = $("#org-name-error");
      const btn = $("#org-name-save");
      errEl.textContent = "";
      btn.disabled = true;
      try {
        const data = await patchOrg(
          JSON.stringify({ name: $("#org_name").value.trim() }),
          false
        );
        const ident = $("#org-identity-name");
        if (ident && data && data.name) ident.textContent = data.name;
        toast("Organization name updated.", "success");
      } catch (err) {
        errEl.textContent = err.message || "Couldn't update the name.";
        toast("Couldn't update the name.", "error");
      } finally {
        btn.disabled = false;
      }
    });
  }

  // ---- Logo ---------------------------------------------------------------
  const logoForm = $("#org-logo-form");
  if (logoForm) {
    logoForm.addEventListener("submit", async function (e) {
      e.preventDefault();
      const errEl = $("#org-logo-error");
      const btn = $("#org-logo-save");
      const input = $("#org_logo");
      errEl.textContent = "";
      if (!input.files || !input.files[0]) {
        errEl.textContent = "Choose an image file first.";
        return;
      }
      const fd = new FormData();
      fd.append("logo", input.files[0]);
      btn.disabled = true;
      try {
        const data = await patchOrg(fd, true);
        applyLogo(data && data.logo_url);
        logoForm.reset();
        const removeBtn = $("#org-logo-remove");
        if (removeBtn) removeBtn.hidden = false;
        toast("Logo updated.", "success");
      } catch (err) {
        errEl.textContent = err.message || "Couldn't upload the logo.";
        toast("Couldn't upload the logo.", "error");
      } finally {
        btn.disabled = false;
      }
    });
  }

  const removeBtn = $("#org-logo-remove");
  if (removeBtn) {
    removeBtn.addEventListener("click", async function () {
      const errEl = $("#org-logo-error");
      errEl.textContent = "";
      removeBtn.disabled = true;
      try {
        const fd = new FormData();
        fd.append("logo", "");
        await patchOrg(fd, true);
        applyLogo(null);
        removeBtn.hidden = true;
        toast("Logo removed.", "success");
      } catch (err) {
        errEl.textContent = err.message || "Couldn't remove the logo.";
        toast("Couldn't remove the logo.", "error");
      } finally {
        removeBtn.disabled = false;
      }
    });
  }
})();
