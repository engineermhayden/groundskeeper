/*
 * Groundskeeper™ PWA bootstrap (Step 16).
 *  - Registers the root-scoped service worker.
 *  - Shows an "Install app" affordance via the beforeinstallprompt event.
 *  - Renders an offline banner and reacts to connectivity changes.
 *  - Surfaces a refresh toast when a new service worker is waiting.
 */
(function () {
  "use strict";

  // ---- Offline / realtime banner -----------------------------------------
  // Two independent signals drive the footer banner:
  //   1. navigator.onLine  — the browser has no network at all.
  //   2. realtime socket   — the live websocket (notifications) is down.
  // The header status dot reacts instantly; the banner waits out a grace
  // period (REALTIME_OFFLINE_GRACE_SECONDS, surfaced via the indicator's
  // data-grace attribute) so brief reconnect blips don't flash a banner.
  var realtimeUp = true; // optimistic until a socket reports otherwise
  var graceTimer = null;

  function graceMs() {
    var el = document.getElementById("realtime-indicator");
    var secs = el ? parseInt(el.getAttribute("data-grace"), 10) : NaN;
    if (!isFinite(secs) || secs < 0) secs = 10;
    return secs * 1000;
  }

  function ensureBanner() {
    var el = document.getElementById("offline-banner");
    if (!el) {
      el = document.createElement("div");
      el.id = "offline-banner";
      el.className = "offline-banner";
      el.setAttribute("role", "status");
      el.setAttribute("aria-live", "polite");
      el.hidden = true;
      el.innerHTML =
        '<span class="offline-dot" aria-hidden="true"></span>' +
        '<span class="offline-text"></span>';
      document.body.appendChild(el);
    }
    return el;
  }

  function showBanner(message) {
    var banner = ensureBanner();
    banner.querySelector(".offline-text").textContent = message;
    banner.hidden = false;
  }

  function hideBanner() {
    ensureBanner().hidden = true;
  }

  // Recompute the header dot + footer banner from the current signals.
  function refresh() {
    var navOffline = !navigator.onLine;
    var connected = !navOffline && realtimeUp;

    // Header status dot reflects the live state immediately.
    var ind = document.getElementById("realtime-indicator");
    if (ind) {
      ind.classList.toggle("is-up", connected);
      ind.classList.toggle("is-down", !connected);
      var label = navOffline
        ? "Offline"
        : realtimeUp
        ? "Live updates connected"
        : "Reconnecting to live updates…";
      ind.title = label;
      var srLabel = ind.querySelector(".sr-only");
      if (srLabel) srLabel.textContent = "Live updates: " + label.toLowerCase();
    }
    document.documentElement.classList.toggle("is-offline", !connected);

    // Footer banner: navigator-offline shows immediately; a live-socket drop
    // waits out the grace period before nagging the user.
    if (navOffline) {
      if (graceTimer) {
        clearTimeout(graceTimer);
        graceTimer = null;
      }
      showBanner("You\u2019re offline. We\u2019ll reconnect automatically when your connection returns.");
    } else if (realtimeUp) {
      if (graceTimer) {
        clearTimeout(graceTimer);
        graceTimer = null;
      }
      hideBanner();
    } else if (!graceTimer) {
      // Online but the live socket is down: arm the grace timer once.
      graceTimer = setTimeout(function () {
        graceTimer = null;
        if (navigator.onLine && !realtimeUp) {
          showBanner("Reconnecting to live updates\u2026 new activity may be delayed.");
        }
      }, graceMs());
    }
  }

  // Public API for socket clients (e.g. notifications.js) to report state.
  window.gkSetRealtime = function (connected) {
    realtimeUp = !!connected;
    refresh();
  };

  window.addEventListener("online", refresh);
  window.addEventListener("offline", refresh);
  document.addEventListener("DOMContentLoaded", refresh);

  // ---- Install prompt -----------------------------------------------------
  let deferredPrompt = null;

  function showInstallButton() {
    const btn = document.getElementById("pwa-install");
    if (btn) btn.hidden = false;
  }

  window.addEventListener("beforeinstallprompt", function (e) {
    e.preventDefault();
    deferredPrompt = e;
    showInstallButton();
  });

  window.gkInstallApp = async function () {
    if (!deferredPrompt) return;
    deferredPrompt.prompt();
    try {
      await deferredPrompt.userChoice;
    } catch (_) {
      /* ignore */
    }
    deferredPrompt = null;
    const btn = document.getElementById("pwa-install");
    if (btn) btn.hidden = true;
  };

  window.addEventListener("appinstalled", function () {
    const btn = document.getElementById("pwa-install");
    if (btn) btn.hidden = true;
    deferredPrompt = null;
  });

  // ---- Service worker registration ---------------------------------------
  if ("serviceWorker" in navigator) {
    window.addEventListener("load", function () {
      navigator.serviceWorker
        .register("/sw.js", { scope: "/" })
        .then(function (reg) {
          reg.addEventListener("updatefound", function () {
            const sw = reg.installing;
            if (!sw) return;
            sw.addEventListener("statechange", function () {
              if (sw.state === "installed" && navigator.serviceWorker.controller) {
                // A new version is ready; nudge the user to refresh.
                if (window.gkToast) {
                  window.gkToast("A new version is available.", {
                    actionLabel: "Refresh",
                    onAction: function () {
                      sw.postMessage("skipWaiting");
                      location.reload();
                    },
                  });
                }
              }
            });
          });
        })
        .catch(function () {
          /* registration failure is non-fatal */
        });
    });
  }
})();
