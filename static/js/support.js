(function () {
  "use strict";

  const root = document.getElementById("gk-support");
  if (!root) return;

  const email = root.getAttribute("data-support-email") || "support@groundskeeper.app";

  const btn = document.createElement("button");
  btn.type = "button";
  btn.className = "support-fab";
  btn.setAttribute("aria-label", "Contact support");
  btn.innerHTML = '<span aria-hidden="true">💬</span><span class="support-fab-label">Support</span>';
  btn.addEventListener("click", function () {
    window.location.href =
      "mailto:" + email + "?subject=" + encodeURIComponent("Groundskeeper support request");
  });
  root.appendChild(btn);
})();
