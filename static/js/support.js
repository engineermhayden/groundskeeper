/*
 * Groundskeeper™ support widget (Step 16).
 * Loads the Rocket.Chat Livechat widget when configured (data-rocketchat-url
 * on #gk-support), otherwise renders a lightweight fallback launcher that
 * opens a support email. Fully keyboard accessible.
 */
(function () {
  "use strict";

  const root = document.getElementById("gk-support");
  if (!root) return;

  const rcUrl = (root.getAttribute("data-rocketchat-url") || "").trim();
  const email = root.getAttribute("data-support-email") || "support@groundskeeper.app";

  if (rcUrl) {
    // Official Rocket.Chat Livechat embed snippet.
    try {
      (function (w, d, s, u) {
        w.RocketChat = function (c) {
          w.RocketChat._.push(c);
        };
        w.RocketChat._ = [];
        w.RocketChat.url = u;
        const h = d.getElementsByTagName(s)[0];
        const j = d.createElement(s);
        j.async = true;
        j.src = u.replace(/\/+$/, "") + "/livechat/rocketchat-livechat.min.js?_=" + Date.now();
        h.parentNode.insertBefore(j, h);
      })(window, document, "script", rcUrl);
      return;
    } catch (_) {
      /* fall through to fallback launcher */
    }
  }

  // Fallback: a floating "Support" button that opens an email.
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
