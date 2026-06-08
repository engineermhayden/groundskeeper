/* Groundskeeper™, AI Assistant console (Step 14)
 * Vanilla JS over the DRF /api/ai/* endpoints. Chat-bubble interface with:
 *   - AI History (persisted AIResponse rows rendered as bubbles)
 *   - generic assistant + work-order assistant + move-out summarizer
 *   - receipt/invoice OCR auto-extract (image upload / camera capture)
 *   - per-plan daily quota pill (429 handling)
 *   - pre-canned prompt chips
 *   - voice dictation (Web Speech API) + text-to-speech
 * Generic AI branding, never names the provider. Zero fallback content.
 */
(function () {
  "use strict";

  const $ = (sel, root) => (root || document).querySelector(sel);

  function getCookie(name) {
    const m = document.cookie.match("(^|;)\\s*" + name + "\\s*=\\s*([^;]+)");
    return m ? decodeURIComponent(m.pop()) : "";
  }
  async function api(url, opts) {
    const res = await fetch(url, Object.assign({ credentials: "same-origin" }, opts));
    if (res.status === 204) return null;
    let body = null;
    try { body = await res.json(); } catch (e) { /* no body */ }
    if (!res.ok) {
      const err = new Error((body && body.detail) || res.statusText);
      err.status = res.status; err.body = body;
      throw err;
    }
    return body;
  }
  function postJSON(url, payload) {
    return api(url, {
      method: "POST",
      headers: { "X-CSRFToken": getCookie("csrftoken"), "Content-Type": "application/json" },
      body: JSON.stringify(payload || {}),
    });
  }
  function postForm(url, formData) {
    return api(url, {
      method: "POST",
      headers: { "X-CSRFToken": getCookie("csrftoken") },
      body: formData,
    });
  }

  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (m) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  const fmtTime = (s) => (s ? new Date(s).toLocaleString() : "");

  // ---- Toasts -------------------------------------------------------------
  const toastStack = $("#toast-stack");
  function toast(msg, kind) {
    const el = document.createElement("div");
    el.className = "toast" + (kind ? " " + kind : "");
    el.innerHTML = `<span>${esc(msg)}</span>`;
    toastStack.appendChild(el);
    setTimeout(() => el.remove(), 5000);
  }

  // ---- Elements -----------------------------------------------------------
  const thread = $("#ai-thread");
  const threadLoading = $("#thread-loading");
  const threadEmpty = $("#thread-empty");
  const featureSel = $("#feature-select");
  const input = $("#ai-input");
  const composer = $("#ai-composer");
  const sendBtn = $("#btn-send");
  const micBtn = $("#btn-mic");
  const quotaPill = $("#quota-pill");
  const banner = $("#ai-banner");
  const promptChips = $("#prompt-chips");
  const ocrFile = $("#ocr-file");
  const attachBtn = $("#btn-attach");
  const clearBtn = $("#btn-clear");

  let canUseAI = false;

  // ---- Quota + access banner ---------------------------------------------
  async function refreshQuota() {
    try {
      const q = await api("/api/ai/quota/");
      canUseAI = !!q.can_use_ai;
      renderQuota(q.quota);
      renderBanner(q);
    } catch (e) {
      quotaPill.textContent = "AI";
    }
  }
  function renderQuota(quota) {
    if (!quota) { quotaPill.textContent = "AI"; return; }
    if (quota.unlimited) {
      quotaPill.innerHTML = `<strong>${quota.used}</strong> used · Unlimited`;
      quotaPill.classList.remove("warn", "over");
      return;
    }
    quotaPill.innerHTML = `<strong>${quota.used}</strong> / ${quota.limit} today`;
    quotaPill.classList.toggle("warn", quota.percent_used >= 80 && quota.percent_used < 100);
    quotaPill.classList.toggle("over", quota.percent_used >= 100);
  }
  function renderBanner(q) {
    if (q.enabled && q.can_use_ai) { banner.hidden = true; return; }
    banner.hidden = false;
    banner.classList.add("warn");
    if (!q.enabled) {
      banner.innerHTML = `<p>${esc(q.reason || "AI is not available on your account.")}</p>` +
        (q.requires_org_key
          ? `<p class="muted">An organization-level AI key is required for Enterprise.</p>`
          : `<p class="muted"><a href="/app/ai-settings/">Add your own AI key</a> to enable AI features.</p>`);
    } else if (q.quota && !q.quota.allowed) {
      banner.innerHTML = `<p>You've reached your plan's daily AI limit (${q.quota.limit}). Try again tomorrow or upgrade your plan.</p>`;
    }
    setComposerEnabled(false);
  }
  function setComposerEnabled(on) {
    input.disabled = !on; sendBtn.disabled = !on;
    if (attachBtn) attachBtn.disabled = !on;
  }

  // ---- Pre-canned prompts -------------------------------------------------
  async function loadPrompts() {
    try {
      const data = await api("/api/ai/prompts/?feature=" + encodeURIComponent(featureSel.value));
      promptChips.innerHTML = "";
      (data.prompts || []).forEach((p) => {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "ai-chip";
        b.textContent = p.label;
        b.addEventListener("click", () => {
          input.value = p.prompt;
          input.focus();
        });
        promptChips.appendChild(b);
      });
    } catch (e) { /* non-fatal */ }
  }

  // ---- AI History (bubbles) ----------------------------------------------
  async function loadHistory() {
    threadLoading.hidden = false;
    try {
      const data = await api("/api/ai-history/?ordering=created_at&page_size=50");
      const rows = data.results || data || [];
      threadLoading.hidden = true;
      clearBubbles();
      if (!rows.length) { threadEmpty.hidden = false; return; }
      threadEmpty.hidden = true;
      rows.forEach(renderResponseBubbles);
      scrollToEnd();
    } catch (e) {
      threadLoading.hidden = true;
      toast("Couldn't load AI history.", "error");
    }
  }
  function clearBubbles() {
    thread.querySelectorAll(".ai-bubble").forEach((n) => n.remove());
  }

  function bubble(role, html, meta) {
    const el = document.createElement("div");
    el.className = "ai-bubble " + role;
    el.innerHTML =
      `<div class="ai-bubble-body">${html}</div>` +
      (meta ? `<div class="ai-bubble-meta">${meta}</div>` : "");
    thread.appendChild(el);
    return el;
  }
  function featureLabel(f) {
    return { assistant: "Assistant", work_order: "Work-order", receipt_ocr: "Receipt OCR",
      invoice_ocr: "Invoice OCR", moveout_summary: "Move-out" }[f] || "AI";
  }
  function renderResponseBubbles(r) {
    if (r.prompt) bubble("user", esc(r.prompt).replace(/\n/g, "<br>"));
    if (r.status === "error") {
      bubble("ai error",
        `<em>AI request failed:</em> ${esc(r.error || "Unknown error.")}`,
        `${featureLabel(r.feature)} · ${fmtTime(r.created_at)}`);
      return;
    }
    let body;
    if (r.response_json && Object.keys(r.response_json).length) {
      body = `<pre class="ai-json">${esc(JSON.stringify(r.response_json, null, 2))}</pre>`;
    } else {
      body = esc(r.response_text || "").replace(/\n/g, "<br>");
    }
    const el = bubble("ai", body,
      `${featureLabel(r.feature)} · ${fmtTime(r.created_at)} · ${r.total_tokens || 0} tokens`);
    addSpeakBtn(el, r.response_text || JSON.stringify(r.response_json || {}));
  }

  // ---- Text-to-speech -----------------------------------------------------
  function addSpeakBtn(bubbleEl, text) {
    if (!("speechSynthesis" in window) || !text) return;
    const meta = bubbleEl.querySelector(".ai-bubble-meta");
    if (!meta) return;
    const b = document.createElement("button");
    b.type = "button"; b.className = "ai-speak"; b.title = "Read aloud"; b.textContent = "🔊";
    b.addEventListener("click", () => {
      try {
        window.speechSynthesis.cancel();
        window.speechSynthesis.speak(new SpeechSynthesisUtterance(text));
      } catch (e) { /* ignore */ }
    });
    meta.appendChild(b);
  }

  function scrollToEnd() { thread.scrollTop = thread.scrollHeight; }

  // ---- Sending a text prompt ---------------------------------------------
  async function send() {
    const text = (input.value || "").trim();
    if (!text) return;
    threadEmpty.hidden = true;
    bubble("user", esc(text).replace(/\n/g, "<br>"));
    const pending = bubble("ai pending", `<span class="spinner sm"></span> Thinking…`);
    input.value = "";
    scrollToEnd();
    setComposerEnabled(false);

    const feature = featureSel.value;
    try {
      let data;
      if (feature === "moveout_summary") {
        data = await postJSON("/api/ai/moveout-summary/", { text });
      } else {
        data = await postJSON("/api/ai/assist/", { prompt: text, feature });
      }
      pending.remove();
      renderResponseBubbles(data);
      if (data.quota) renderQuota(data.quota);
      scrollToEnd();
    } catch (e) {
      pending.remove();
      handleSendError(e, text);
    } finally {
      setComposerEnabled(canUseAI);
    }
  }

  function handleSendError(e, originalText) {
    if (e.status === 429) {
      const lim = e.body && e.body.quota ? e.body.quota.limit : "";
      bubble("ai error", `<em>Daily AI limit reached${lim ? " (" + lim + ")" : ""}.</em> Try again tomorrow or upgrade your plan.`);
      if (e.body && e.body.quota) renderQuota(e.body.quota);
      setComposerEnabled(false);
    } else if (e.status === 403) {
      bubble("ai error", `<em>AI unavailable:</em> ${esc((e.body && e.body.detail) || e.message)}`);
      setComposerEnabled(false);
    } else {
      bubble("ai error", `<em>AI request failed:</em> ${esc((e.body && e.body.detail) || e.message)}`);
    }
    if (originalText && !input.value) input.value = originalText;
    scrollToEnd();
  }

  // ---- OCR auto-extract ---------------------------------------------------
  function triggerOCR() { ocrFile.click(); }
  ocrFile && ocrFile.addEventListener("change", async () => {
    const file = ocrFile.files && ocrFile.files[0];
    if (!file) return;
    const docType = (featureSel.value === "work_order") ? "receipt" : "receipt";
    threadEmpty.hidden = true;
    bubble("user", `📎 ${esc(file.name)} <span class="muted">(scanning document)</span>`);
    const pending = bubble("ai pending", `<span class="spinner sm"></span> Extracting…`);
    scrollToEnd();
    setComposerEnabled(false);
    const fd = new FormData();
    fd.append("file", file);
    fd.append("document_type", document.getElementById("doc-type") ? document.getElementById("doc-type").value : docType);
    try {
      const data = await postForm("/api/ai/extract/", fd);
      pending.remove();
      renderResponseBubbles(data);
      if (data.quota) renderQuota(data.quota);
      toast("Document extracted.", "ok");
      scrollToEnd();
    } catch (e) {
      pending.remove();
      handleSendError(e, "");
    } finally {
      ocrFile.value = "";
      setComposerEnabled(canUseAI);
    }
  });

  // ---- Voice dictation (Web Speech API) ----------------------------------
  let recog = null, listening = false;
  function setupMic() {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { micBtn.style.display = "none"; return; }
    recog = new SR();
    recog.continuous = false; recog.interimResults = true; recog.lang = "en-US";
    recog.addEventListener("result", (ev) => {
      let txt = "";
      for (let i = ev.resultIndex; i < ev.results.length; i++) txt += ev.results[i][0].transcript;
      input.value = (input.value ? input.value + " " : "") + txt;
    });
    recog.addEventListener("end", () => { listening = false; micBtn.classList.remove("listening"); });
    recog.addEventListener("error", () => { listening = false; micBtn.classList.remove("listening"); });
    micBtn.addEventListener("click", () => {
      if (listening) { recog.stop(); return; }
      try { recog.start(); listening = true; micBtn.classList.add("listening"); }
      catch (e) { /* already started */ }
    });
  }

  // ---- Wiring -------------------------------------------------------------
  composer.addEventListener("submit", (e) => { e.preventDefault(); send(); });
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); }
  });
  featureSel.addEventListener("change", () => {
    loadPrompts();
    $("#ai-hint").textContent = featureSel.value === "moveout_summary"
      ? "Paste move-out details (or a move-out id) to summarize."
      : "Press Enter to send · Shift+Enter for a new line.";
  });
  attachBtn && attachBtn.addEventListener("click", triggerOCR);
  clearBtn && clearBtn.addEventListener("click", () => { clearBubbles(); threadEmpty.hidden = false; });

  // ---- Init ---------------------------------------------------------------
  $("#ai-hint").textContent = "Press Enter to send · Shift+Enter for a new line.";
  setupMic();
  loadPrompts();
  loadHistory();
  refreshQuota();
})();
