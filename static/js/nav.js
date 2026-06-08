/*
 * Groundskeeper™ responsive nav toggle (Step 16).
 * Collapses the primary nav into a hamburger menu on small screens with
 * accessible aria-expanded state and click-outside / Escape dismissal.
 */
(function () {
  "use strict";
  const toggle = document.getElementById("nav-toggle");
  const links = document.getElementById("primary-links");
  if (!toggle || !links) return;
  function setOpen(open) {
    links.classList.toggle("is-open", open);
    toggle.setAttribute("aria-expanded", open ? "true" : "false");
  }

  toggle.addEventListener("click", function () {
    setOpen(!links.classList.contains("is-open"));
  });

  document.addEventListener("click", function (e) {
    if (!links.classList.contains("is-open")) return;
    if (e.target === toggle || toggle.contains(e.target) || links.contains(e.target)) return;
    setOpen(false);
  });

  document.addEventListener("keydown", function (e) {
    if (e.key === "Escape") setOpen(false);
  });
})();

/* Sign the current user out (POST + CSRF) then return to the landing page. */
function gkLogout() {
  function getCookie(name) {
    const m = document.cookie.match("(^|;)\\s*" + name + "\\s*=\\s*([^;]+)");
    return m ? decodeURIComponent(m.pop()) : "";
  }
  fetch("/api/auth/logout/", {
    method: "POST",
    credentials: "same-origin",
    headers: { "X-CSRFToken": getCookie("csrftoken") },
  })
    .catch(function () { /* navigate home regardless */ })
    .finally(function () { window.location.href = "/"; });
}
