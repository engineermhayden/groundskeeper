/* Groundskeeper™, Personal notifications bell (Step 12)
 * Opens the user's private notification channel (/ws/notifications/) for live
 * approvals, quota warnings, new assignments, mentions, and messages, with an
 * unread badge and a dropdown feed. Works site-wide via base.html.
 */
(function () {
  "use strict";

  const bell = document.getElementById("notif-bell");
  const badge = document.getElementById("notif-badge");
  const panel = document.getElementById("notif-panel");
  if (!bell || !panel) return;

  const $ = (s) => document.querySelector(s);
  function getCookie(name) {
    const m = document.cookie.match("(^|;)\\s*" + name + "\\s*=\\s*([^;]+)");
    return m ? decodeURIComponent(m.pop()) : "";
  }
  function csrfHeaders() {
    return { "X-CSRFToken": getCookie("csrftoken"), "Content-Type": "application/json" };
  }
  async function api(url, opts) {
    const res = await fetch(url, Object.assign({ credentials: "same-origin" }, opts));
    if (res.status === 204) return null;
    let body = null; try { body = await res.json(); } catch (e) {}
    if (!res.ok) throw new Error((body && body.detail) || res.statusText);
    return body;
  }
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (m) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  const fmt = (s) => (s ? new Date(s).toLocaleString() : "");

  let unread = 0;
  let items = [];
  let ws = null;

  function setBadge(n) {
    unread = n;
    if (n > 0) { badge.hidden = false; badge.textContent = n > 99 ? "99+" : String(n); }
    else { badge.hidden = true; }
  }

  function iconFor(cat) {
    return ({ approval: "✅", quota_warning: "⚠️", assignment: "🧰", mention: "@", message: "💬", system: "🔔" })[cat] || "🔔";
  }

  function render() {
    if (!items.length) {
      panel.innerHTML = '<div class="notif-empty">No notifications.</div>';
      return;
    }
    panel.innerHTML =
      '<div class="notif-head"><strong>Notifications</strong><button type="button" id="notif-readall" class="notif-link">Mark all read</button></div>' +
      '<ul class="notif-list">' +
      items.slice(0, 20).map((n) => `
        <li class="notif-item${n.is_read ? "" : " unread"} level-${esc(n.level)}" data-id="${n.id}" data-url="${esc(n.link_url || "")}">
          <span class="notif-icon">${iconFor(n.category)}</span>
          <span class="notif-body">
            <span class="notif-title">${esc(n.title)}</span>
            ${n.body ? `<span class="notif-text">${esc(n.body)}</span>` : ""}
            <span class="notif-time">${esc(fmt(n.created_at))}</span>
          </span>
        </li>`).join("") +
      "</ul>";
    panel.querySelectorAll(".notif-item").forEach((el) => {
      el.onclick = async () => {
        const id = el.dataset.id, url = el.dataset.url;
        try { await api(`/api/notifications/${id}/read/`, { method: "POST", headers: csrfHeaders() }); } catch (e) {}
        if (url) location.href = url;
      };
    });
    const ra = $("#notif-readall");
    if (ra) ra.onclick = async (e) => {
      e.stopPropagation();
      try { await api("/api/notifications/read-all/", { method: "POST", headers: csrfHeaders() }); } catch (e) {}
      items = items.map((n) => Object.assign(n, { is_read: true }));
      setBadge(0); render();
    };
  }

  async function loadFeed() {
    try {
      const data = await api("/api/notifications/?ordering=-created_at");
      items = data.results || data;
      render();
    } catch (e) {}
  }

  bell.onclick = (e) => {
    e.stopPropagation();
    const showing = !panel.hidden;
    if (showing) { panel.hidden = true; return; }
    panel.hidden = false;
    loadFeed();
  };
  document.addEventListener("click", (e) => {
    if (!panel.hidden && !panel.contains(e.target) && e.target !== bell) panel.hidden = true;
  });

  function connect() {
    const proto = location.protocol === "https:" ? "wss" : "ws";
    try { ws = new WebSocket(`${proto}://${location.host}/ws/notifications/`); }
    catch (e) { if (window.gkSetRealtime) window.gkSetRealtime(false); return; }
    ws.onopen = () => { if (window.gkSetRealtime) window.gkSetRealtime(true); };
    ws.onmessage = (ev) => {
      let data; try { data = JSON.parse(ev.data); } catch (e) { return; }
      if (data.type === "connected") setBadge(data.unread || 0);
      else if (data.type === "unread") setBadge((data.payload && data.payload.unread) || 0);
      else if (data.type === "notification") {
        const n = data.payload;
        items.unshift(n);
        setBadge(unread + 1);
        if (!panel.hidden) render();
        // Lightweight toast for incoming notifications, if a stack exists.
        const stack = document.getElementById("toasts");
        if (stack) {
          const t = document.createElement("div");
          t.className = "toast";
          t.textContent = n.title;
          stack.appendChild(t);
          setTimeout(() => t.remove(), 4000);
        }
      }
    };
    ws.onclose = () => { if (window.gkSetRealtime) window.gkSetRealtime(false); setTimeout(connect, 4000); };
    ws.onerror = () => { if (window.gkSetRealtime) window.gkSetRealtime(false); try { ws.close(); } catch (e) {} };
  }

  // Initial unread count (works even if the socket is unavailable).
  api("/api/notifications/unread-count/").then((d) => setBadge((d && d.unread) || 0)).catch(() => {});
  connect();
})();
