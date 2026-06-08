/* Groundskeeper™, Messaging console (Step 12)
 * Scoped chat rooms over the DRF API + a Channels WebSocket
 * (/ws/conversations/<id>/) for live messages, typing, presence, and read
 * receipts. Mentions (@) and attachments are surfaced inline.
 */
(function () {
  "use strict";

  const root = document.getElementById("msg-app");
  if (!root) return;
  const CAN_BROADCAST = root.dataset.canBroadcast === "1";
  const $ = (s) => document.querySelector(s);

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
    try { body = await res.json(); } catch (e) {}
    if (!res.ok) {
      const err = new Error((body && (body.detail || JSON.stringify(body))) || res.statusText);
      err.status = res.status; err.body = body;
      throw err;
    }
    return body;
  }
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (m) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  const fmtTime = (s) => (s ? new Date(s).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : "");
  const fmtDate = (s) => (s ? new Date(s).toLocaleDateString() : "");

  function toast(msg, kind) {
    const stack = $("#toasts");
    const el = document.createElement("div");
    el.className = "toast " + (kind || "");
    el.textContent = msg;
    stack.appendChild(el);
    setTimeout(() => el.remove(), 3500);
  }

  // ---- State --------------------------------------------------------------
  let ME = null;
  let CONVOS = [];
  let ORG_USERS = [];
  let active = null;       // active conversation object
  let ws = null;
  let scopeFilter = "";
  let searchTerm = "";
  let replyTo = null;
  let typingTimer = null;
  const presence = new Map();
  const typingUsers = new Map();

  // Highlight @mentions in a message body.
  function renderBody(text) {
    return esc(text).replace(/@([A-Za-z0-9._%+@-]+)/g, '<span class="mention">@$1</span>');
  }

  // ---- Conversation list --------------------------------------------------
  async function loadConvos() {
    $("#convo-loading").hidden = false;
    $("#convo-empty").hidden = true;
    try {
      const data = await api("/api/conversations/?ordering=-last_message_at");
      CONVOS = data.results || data;
      renderConvos();
    } catch (err) {
      toast("Could not load conversations.", "error");
    } finally {
      $("#convo-loading").hidden = true;
    }
  }

  function renderConvos() {
    const list = $("#convo-list");
    let rows = CONVOS.slice();
    if (scopeFilter) rows = rows.filter((c) => c.scope === scopeFilter);
    if (searchTerm) {
      const t = searchTerm.toLowerCase();
      rows = rows.filter((c) => (c.display_title || "").toLowerCase().includes(t));
    }
    $("#convo-empty").hidden = rows.length > 0;
    list.innerHTML = rows.map((c) => {
      const last = c.last_message;
      const unread = c.unread_count || 0;
      return `<li class="convo-item${active && active.id === c.id ? " active" : ""}" data-id="${c.id}">
        <div class="convo-item-top">
          <span class="convo-title">${esc(c.display_title)}</span>
          ${unread ? `<span class="convo-unread">${unread}</span>` : ""}
        </div>
        <div class="convo-item-sub">
          <span class="convo-scope-tag">${esc(scopeLabel(c.scope))}</span>
          <span class="convo-preview">${last ? esc((last.sender_name || "") + ": " + (last.body || "")) : "No messages yet"}</span>
        </div>
      </li>`;
    }).join("");
    list.querySelectorAll(".convo-item").forEach((el) => {
      el.onclick = () => openConvo(Number(el.dataset.id));
    });
  }

  function scopeLabel(scope) {
    return { work_order: "Work order", property: "Property", unit: "Unit", direct: "Direct", broadcast: "Announce" }[scope] || scope;
  }

  // ---- Active conversation ------------------------------------------------
  async function openConvo(id) {
    active = CONVOS.find((c) => c.id === id) || null;
    if (!active) {
      try { active = await api(`/api/conversations/${id}/`); } catch (e) { return; }
    }
    renderConvos();
    $("#msg-placeholder").hidden = true;
    $("#msg-thread").hidden = false;
    $("#thread-title").textContent = active.display_title;
    $("#thread-sub").textContent = scopeLabel(active.scope) + (active.is_broadcast ? " · everyone" : "");
    $("#msg-input").disabled = active.is_broadcast && !CAN_BROADCAST;
    $("#msg-send").disabled = $("#msg-input").disabled;
    $("#btn-add-participant").hidden = active.is_broadcast || active.scope === "direct";
    presence.clear();
    typingUsers.clear();
    await loadMessages();
    connectSocket();
    markRead();
  }

  async function loadMessages() {
    const box = $("#msg-messages");
    box.innerHTML = '<div class="state-panel sm"><div class="spinner"></div></div>';
    try {
      const data = await api(`/api/conversations/${active.id}/messages/?ordering=created_at`);
      const msgs = data.results || data;
      box.innerHTML = "";
      msgs.forEach(appendMessage);
      scrollToBottom();
    } catch (err) {
      box.innerHTML = '<div class="state-panel sm error"><p>Could not load messages.</p></div>';
    }
  }

  function appendMessage(m) {
    const box = $("#msg-messages");
    if (box.querySelector(`[data-mid="${m.id}"]`)) return;
    const mine = ME && m.sender_id === ME.id;
    const el = document.createElement("div");
    if (m.kind === "system") {
      el.className = "msg-system";
      el.dataset.mid = m.id;
      el.innerHTML = esc(m.body);
      box.appendChild(el);
      return;
    }
    el.className = "msg-bubble" + (mine ? " mine" : "");
    el.dataset.mid = m.id;
    const atts = (m.attachments || []).map((a) =>
      `<a class="msg-att" href="${esc(a.url)}" target="_blank" rel="noopener">📎 ${esc(a.name || "attachment")}</a>`
    ).join("");
    el.innerHTML = `
      <div class="msg-meta"><span class="msg-author">${esc(m.sender_name)}</span><span class="msg-time">${fmtTime(m.created_at)}</span></div>
      ${m.reply_to ? `<div class="msg-quote">↪ in reply</div>` : ""}
      <div class="msg-text">${renderBody(m.body)}${m.edited_at ? ' <span class="msg-edited">(edited)</span>' : ""}</div>
      ${atts ? `<div class="msg-atts">${atts}</div>` : ""}
      <div class="msg-row-actions">
        <button type="button" class="msg-mini" data-act="reply">Reply</button>
        ${mine ? '<button type="button" class="msg-mini" data-act="delete">Delete</button>' : ""}
      </div>`;
    el.querySelector('[data-act="reply"]').onclick = () => startReply(m);
    const del = el.querySelector('[data-act="delete"]');
    if (del) del.onclick = () => deleteMessage(m.id);
    box.appendChild(el);
  }

  function scrollToBottom() {
    const box = $("#msg-messages");
    box.scrollTop = box.scrollHeight;
  }

  function startReply(m) {
    replyTo = m;
    $("#msg-reply-banner").hidden = false;
    $("#msg-reply-text").textContent = "Replying to " + m.sender_name + ": " + (m.body || "").slice(0, 60);
    $("#msg-input").focus();
  }
  $("#msg-reply-cancel").onclick = () => { replyTo = null; $("#msg-reply-banner").hidden = true; };

  async function deleteMessage(id) {
    try {
      await api(`/api/messages/${id}/`, { method: "DELETE", headers: csrfHeaders() });
    } catch (err) { toast(err.message || "Could not delete.", "error"); }
  }

  // ---- Sending ------------------------------------------------------------
  $("#msg-form").onsubmit = async (e) => {
    e.preventDefault();
    const input = $("#msg-input");
    const body = input.value.trim();
    if (!body || !active) return;
    input.value = "";
    const payload = { body };
    if (replyTo) payload.reply_to = replyTo.id;
    replyTo = null;
    $("#msg-reply-banner").hidden = true;
    try {
      await api(`/api/conversations/${active.id}/send/`, {
        method: "POST", headers: csrfHeaders(), body: JSON.stringify(payload),
      });
      // Broadcast delivers our message back over the socket.
    } catch (err) {
      toast(err.message || "Could not send.", "error");
      input.value = body;
    }
  };

  $("#msg-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      $("#msg-form").requestSubmit();
    }
  });
  $("#msg-input").addEventListener("input", () => {
    const ta = $("#msg-input");
    ta.style.height = "auto";
    ta.style.height = Math.min(ta.scrollHeight, 140) + "px";
    if (ws && ws.readyState === 1) {
      ws.send(JSON.stringify({ action: "typing", is_typing: true }));
      clearTimeout(typingTimer);
      typingTimer = setTimeout(() => {
        if (ws && ws.readyState === 1) ws.send(JSON.stringify({ action: "typing", is_typing: false }));
      }, 1500);
    }
  });

  async function markRead() {
    if (!active) return;
    try { await api(`/api/conversations/${active.id}/read/`, { method: "POST", headers: csrfHeaders() }); } catch (e) {}
    if (ws && ws.readyState === 1) ws.send(JSON.stringify({ action: "read" }));
    const c = CONVOS.find((x) => x.id === active.id);
    if (c) { c.unread_count = 0; renderConvos(); }
  }

  // ---- WebSocket ----------------------------------------------------------
  function connectSocket() {
    if (ws) { try { ws.close(); } catch (e) {} ws = null; }
    const proto = location.protocol === "https:" ? "wss" : "ws";
    setConn("connecting");
    ws = new WebSocket(`${proto}://${location.host}/ws/conversations/${active.id}/`);
    ws.onopen = () => { setConn("on"); ws.send(JSON.stringify({ action: "presence_ping" })); };
    ws.onclose = () => { setConn("off"); };
    ws.onerror = () => setConn("off");
    ws.onmessage = (ev) => {
      let data; try { data = JSON.parse(ev.data); } catch (e) { return; }
      const p = data.payload;
      switch (data.type) {
        case "message":
          appendMessage(p); scrollToBottom();
          if (ME && p.sender_id !== ME.id) markRead();
          bumpConvoPreview(p);
          break;
        case "message_update":
          if (p.deleted) { const n = $(`[data-mid="${p.id}"]`); if (n) n.remove(); }
          break;
        case "presence": handlePresence(p); break;
        case "typing": handleTyping(p); break;
        case "receipt": break;
      }
    };
  }
  function setConn(state) {
    const dot = $("#thread-conn");
    if (dot) dot.className = "conn-dot " + state;
  }
  function bumpConvoPreview(m) {
    const c = CONVOS.find((x) => x.id === (m.conversation || (active && active.id)));
    if (c) { c.last_message = { body: m.body, sender_name: m.sender_name, created_at: m.created_at }; renderConvos(); }
  }
  function handlePresence(p) {
    if (p.event === "leave") presence.delete(p.user_id);
    else {
      presence.set(p.user_id, p.name);
      if (p.event === "join" && ws && ws.readyState === 1 && ME && p.user_id !== ME.id) {
        ws.send(JSON.stringify({ action: "presence_ping" }));
      }
    }
    renderPresence();
  }
  function renderPresence() {
    const box = $("#thread-presence");
    const names = Array.from(presence.values());
    box.textContent = names.length ? `● ${names.length} online` : "";
    box.title = names.join(", ");
  }
  function handleTyping(p) {
    if (p.is_typing) typingUsers.set(p.user_id, p.name); else typingUsers.delete(p.user_id);
    const names = Array.from(typingUsers.values());
    $("#msg-typing").textContent = names.length
      ? names.join(", ") + (names.length === 1 ? " is typing…" : " are typing…") : "";
    clearTimeout(handleTyping._t);
    handleTyping._t = setTimeout(() => { typingUsers.clear(); $("#msg-typing").textContent = ""; }, 4000);
  }

  // ---- Participant + mute -------------------------------------------------
  $("#btn-mute").onclick = async () => {
    if (!active) return;
    try {
      const r = await api(`/api/conversations/${active.id}/mute/`, {
        method: "POST", headers: csrfHeaders(), body: JSON.stringify({ is_muted: true }),
      });
      toast(r.is_muted ? "Muted." : "Unmuted.", "ok");
    } catch (e) { toast("Could not update.", "error"); }
  };
  $("#btn-add-participant").onclick = async () => {
    if (!active) return;
    const id = prompt("Add participant, enter the user's email:");
    if (!id) return;
    const user = ORG_USERS.find((u) => u.email === id.trim());
    if (!user) { toast("No user with that email.", "error"); return; }
    try {
      await api(`/api/conversations/${active.id}/add-participant/`, {
        method: "POST", headers: csrfHeaders(), body: JSON.stringify({ user: user.id }),
      });
      toast("Participant added.", "ok");
    } catch (e) { toast("Could not add participant.", "error"); }
  };

  // ---- New conversation modal ---------------------------------------------
  const modal = $("#convo-modal");
  function openModal() {
    populateParticipants();
    $("#opt-broadcast").hidden = !CAN_BROADCAST;
    $("#convo-form-error").hidden = true;
    modal.hidden = false;
  }
  function closeModal() { modal.hidden = true; }
  $("#btn-new-convo").onclick = openModal;
  $("#convo-modal-close").onclick = closeModal;
  $("#convo-cancel").onclick = closeModal;
  $("#convo-scope").onchange = () => {
    const isBroadcast = $("#convo-scope").value === "broadcast";
    $("#convo-participants-wrap").style.display = isBroadcast ? "none" : "";
  };
  function populateParticipants() {
    const sel = $("#convo-participants");
    sel.innerHTML = ORG_USERS.filter((u) => !ME || u.id !== ME.id)
      .map((u) => `<option value="${u.id}">${esc(u.display_name)} (${esc(u.email)})</option>`).join("");
  }
  $("#convo-form").onsubmit = async (e) => {
    e.preventDefault();
    const scope = $("#convo-scope").value;
    const title = $("#convo-title").value.trim();
    const ids = Array.from($("#convo-participants").selectedOptions).map((o) => Number(o.value));
    try {
      const convo = await api("/api/conversations/", {
        method: "POST", headers: csrfHeaders(),
        body: JSON.stringify({ scope, title, participant_ids: ids }),
      });
      closeModal();
      $("#convo-title").value = "";
      await loadConvos();
      openConvo(convo.id);
    } catch (err) {
      const e2 = $("#convo-form-error");
      e2.textContent = err.message || "Could not create conversation.";
      e2.hidden = false;
    }
  };

  // ---- Filters / search ---------------------------------------------------
  document.querySelectorAll(".chip-filter").forEach((b) => {
    b.onclick = () => {
      document.querySelectorAll(".chip-filter").forEach((x) => x.classList.remove("active"));
      b.classList.add("active");
      scopeFilter = b.dataset.scope;
      renderConvos();
    };
  });
  let searchT;
  $("#convo-search").addEventListener("input", (e) => {
    clearTimeout(searchT);
    searchT = setTimeout(() => { searchTerm = e.target.value.trim(); renderConvos(); }, 200);
  });

  // ---- Boot ---------------------------------------------------------------
  async function boot() {
    try { ME = await api("/api/auth/me/"); } catch (e) {}
    try { ORG_USERS = await api("/api/auth/org-users/"); } catch (e) { ORG_USERS = []; }
    await loadConvos();
    // Deep-link ?c=<id>
    const params = new URLSearchParams(location.search);
    const cid = params.get("c");
    if (cid) openConvo(Number(cid));
  }
  boot();
})();
