/*
 * Groundskeeper™ shared UI helpers (Step 16).
 * Exposes a global toast stack (window.gkToast) used across the app shell,
 * PWA update prompts, support widget, and any page without its own stack.
 */
(function () {
  "use strict";

  function stack() {
    let el = document.getElementById("gk-toast-stack");
    if (!el) {
      el = document.createElement("div");
      el.id = "gk-toast-stack";
      el.className = "toast-stack";
      el.setAttribute("role", "region");
      el.setAttribute("aria-live", "polite");
      el.setAttribute("aria-label", "Notifications");
      document.body.appendChild(el);
    }
    return el;
  }

  /**
   * Show a toast.
   * @param {string} msg
   * @param {object} [opts] { kind: 'success'|'error'|'info', timeout, actionLabel, onAction }
   */
  window.gkToast = function (msg, opts) {
    opts = opts || {};
    const t = document.createElement("div");
    t.className = "toast" + (opts.kind ? " " + opts.kind : "");
    t.setAttribute("role", opts.kind === "error" ? "alert" : "status");

    const span = document.createElement("span");
    span.className = "msg";
    span.textContent = msg;
    t.appendChild(span);

    if (opts.actionLabel) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.className = "toast-action";
      btn.textContent = opts.actionLabel;
      btn.addEventListener("click", function () {
        try {
          if (opts.onAction) opts.onAction();
        } finally {
          dismiss();
        }
      });
      t.appendChild(btn);
    }

    const close = document.createElement("button");
    close.type = "button";
    close.setAttribute("aria-label", "Dismiss");
    close.textContent = "✕";
    close.addEventListener("click", dismiss);
    t.appendChild(close);

    stack().appendChild(t);
    const timer = setTimeout(dismiss, opts.timeout || 6000);

    function dismiss() {
      clearTimeout(timer);
      if (t.parentNode) t.parentNode.removeChild(t);
    }
    return dismiss;
  };
})();
