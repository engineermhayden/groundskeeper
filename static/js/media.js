/* Groundskeeper™, Media Library UI (Step 9)
 * Vanilla JS client over the DRF /api/media/ endpoints.
 *
 * Uploads go DIRECT to S3 from the browser using short-lived presigned URLs:
 *   - small files  -> single presigned PUT
 *   - large videos -> S3 multipart (one presigned URL per ~8 MiB chunk)
 * When object storage is not configured the client falls back to a single
 * server-side multipart/form-data POST (also used for quick camera captures).
 * Soft delete shows an Undo toast; restore + a "Show trash" view are wired in.
 */
(function () {
  "use strict";

  const CAN_UPLOAD = !!window.GK_CAN_UPLOAD;
  const PART_SIZE = 8 * 1024 * 1024; // keep in sync with s3.DEFAULT_PART_SIZE
  const MULTIPART_THRESHOLD = 8 * 1024 * 1024;
  const $ = (s, r) => (r || document).querySelector(s);

  // ---- CSRF + API ---------------------------------------------------------
  function getCookie(name) {
    const m = document.cookie.match("(^|;)\\s*" + name + "\\s*=\\s*([^;]+)");
    return m ? decodeURIComponent(m.pop()) : "";
  }
  async function api(url, opts) {
    opts = opts || {};
    const headers = Object.assign({ "X-CSRFToken": getCookie("csrftoken") }, opts.headers || {});
    if (opts.json !== undefined) {
      headers["Content-Type"] = "application/json";
      opts.body = JSON.stringify(opts.json);
    }
    const res = await fetch(url, Object.assign({ credentials: "same-origin" }, opts, { headers }));
    if (res.status === 204) return null;
    let body = null;
    try { body = await res.json(); } catch (e) { /* no body */ }
    if (!res.ok) {
      const err = new Error((body && (body.detail || JSON.stringify(body))) || res.statusText);
      err.status = res.status; err.body = body; throw err;
    }
    return body;
  }

  // ---- Helpers ------------------------------------------------------------
  const esc = (s) => String(s == null ? "" : s).replace(/[&<>"']/g, (m) => (
    { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[m]));
  const fmtBytes = (n) => {
    if (n == null) return "";
    const u = ["B", "KB", "MB", "GB", "TB"]; let i = 0; let v = n;
    while (v >= 1024 && i < u.length - 1) { v /= 1024; i++; }
    return v.toFixed(v < 10 && i > 0 ? 1 : 0) + " " + u[i];
  };
  const TYPE_ICON = { image: "🖼️", video: "🎬", document: "📄", audio: "🎧", other: "📦" };

  // ---- Toasts -------------------------------------------------------------
  const toastStack = $("#toasts");
  function toast(msg, opts) {
    opts = opts || {};
    const el = document.createElement("div");
    el.className = "toast " + (opts.kind || "");
    el.innerHTML = `<span>${esc(msg)}</span>`;
    if (opts.action) {
      const btn = document.createElement("button");
      btn.className = "toast-action"; btn.textContent = opts.action;
      btn.onclick = () => { opts.onAction && opts.onAction(); el.remove(); };
      el.appendChild(btn);
    }
    toastStack.appendChild(el);
    setTimeout(() => el.remove(), opts.timeout || 6000);
  }

  // ---- State --------------------------------------------------------------
  const state = { properties: [], units: [], tags: [], items: [], trash: false };

  // ---- Reference / filter data -------------------------------------------
  async function loadFilters() {
    try {
      const [props, units, tags] = await Promise.all([
        api("/api/properties/?page_size=500"),
        api("/api/units/?page_size=500"),
        api("/api/reference/media-tags/?page_size=200").catch(() => null),
      ]);
      state.properties = (props && props.results) || [];
      state.units = (units && units.results) || [];
      state.tags = (tags && (tags.results || tags)) || [];
    } catch (e) { /* filters are best-effort */ }
    const pSel = $("#filter-property");
    state.properties.forEach((p) => {
      pSel.insertAdjacentHTML("beforeend",
        `<option value="${p.id}">#${esc(p.property_number)}, ${esc(p.name)}</option>`);
    });
    const tSel = $("#filter-tag");
    state.tags.forEach((t) => {
      tSel.insertAdjacentHTML("beforeend", `<option value="${esc(t.slug)}">${esc(t.name)}</option>`);
    });
    refreshUnitFilter();
  }
  function refreshUnitFilter() {
    const pid = $("#filter-property").value;
    const uSel = $("#filter-unit");
    uSel.innerHTML = '<option value="">All units</option>';
    state.units
      .filter((u) => !pid || String(u.property) === String(pid))
      .forEach((u) => uSel.insertAdjacentHTML("beforeend",
        `<option value="${u.id}">${esc(u.property_number || "")} / ${esc(u.unit_number)}</option>`));
  }

  // ---- Gallery ------------------------------------------------------------
  const panel = $("#panel");
  function setPanel(html) { panel.innerHTML = html; }

  async function loadGallery() {
    setPanel('<div class="state-panel"><div class="spinner"></div><p>Loading media…</p></div>');
    const qs = new URLSearchParams();
    const q = $("#search").value.trim();
    if (q) qs.set("search", q);
    const pid = $("#filter-property").value; if (pid) qs.set("property", pid);
    const uid = $("#filter-unit").value; if (uid) qs.set("unit", uid);
    const type = $("#filter-type").value; if (type) qs.set("media_type", type);
    const tag = $("#filter-tag").value; if (tag) qs.set("tag", tag);
    qs.set("upload_status", "completed");
    qs.set("ordering", "-created_at");
    qs.set("page_size", "60");
    if (state.trash) qs.set("include_deleted", "true");
    try {
      const data = await api("/api/media/assets/?" + qs.toString());
      let items = (data && data.results) || [];
      if (state.trash) items = items.filter((i) => i.is_deleted);
      state.items = items;
      renderGallery(items);
    } catch (e) {
      setPanel(`<div class="state-panel error"><p>Could not load media.</p>
        <button class="btn-ghost" id="retry">Retry</button></div>`);
      $("#retry").onclick = loadGallery;
    }
  }

  function renderGallery(items) {
    if (!items.length) {
      setPanel(`<div class="state-panel"><p>${state.trash ? "Trash is empty." : "No media yet."}</p>
        ${!state.trash && CAN_UPLOAD ? '<p class="muted">Use Upload or Capture to add photos &amp; videos.</p>' : ""}</div>`);
      return;
    }
    const cards = items.map((m) => {
      const thumb = m.thumbnail_url
        ? `<img loading="lazy" src="${esc(m.thumbnail_url)}" alt="${esc(m.title || m.original_filename)}" />`
        : `<div class="media-icon">${TYPE_ICON[m.media_type] || "📦"}</div>`;
      const tags = (m.tag_slugs || []).map((t) => `<span class="badge">${esc(t)}</span>`).join("");
      const scope = m.property_number
        ? `#${esc(m.property_number)}${m.unit_number ? " / " + esc(m.unit_number) : ""}` : "";
      const ver = m.version > 1 ? `<span class="badge muted">v${m.version}</span>` : "";
      const actions = state.trash
        ? `<button class="btn-ghost sm" data-restore="${m.id}">Restore</button>`
        : (CAN_UPLOAD ? `<button class="icon-btn sm" data-del="${m.id}" title="Delete">🗑</button>` : "");
      return `<figure class="media-card" data-open="${m.id}">
        <div class="media-thumb">${thumb}<span class="media-type-chip">${esc(m.media_type)}</span></div>
        <figcaption>
          <strong>${esc(m.title || m.original_filename || "Untitled")}</strong>
          <span class="muted small">${esc(scope)} · ${esc(fmtBytes(m.file_size))}</span>
          <div class="media-tags">${ver}${tags}</div>
        </figcaption>
        <div class="media-actions">${actions}</div>
      </figure>`;
    }).join("");
    setPanel(`<div class="media-grid">${cards}</div>`);
  }

  // ---- Upload -------------------------------------------------------------
  const uploadsEl = $("#uploads");
  function uploadRow(name) {
    const el = document.createElement("div");
    el.className = "upload-row";
    el.innerHTML = `<span class="upload-name">${esc(name)}</span>
      <span class="upload-bar"><span class="upload-fill"></span></span>
      <span class="upload-pct">0%</span>`;
    uploadsEl.appendChild(el);
    return {
      set: (pct) => { el.querySelector(".upload-fill").style.width = pct + "%";
        el.querySelector(".upload-pct").textContent = Math.round(pct) + "%"; },
      done: (ok) => { el.classList.add(ok ? "ok" : "err");
        el.querySelector(".upload-pct").textContent = ok ? "✓" : "✕";
        setTimeout(() => el.remove(), 2500); },
    };
  }

  function uploadMeta(extra) {
    const meta = Object.assign({}, extra || {});
    const pid = $("#filter-property").value; if (pid) meta.property = pid;
    const uid = $("#filter-unit").value; if (uid) meta.unit = uid;
    return meta;
  }

  async function putWithProgress(url, blob, contentType, onProgress) {
    // XHR gives us upload progress events that fetch() cannot.
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open("PUT", url);
      if (contentType) xhr.setRequestHeader("Content-Type", contentType);
      xhr.upload.onprogress = (e) => { if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total); };
      xhr.onload = () => (xhr.status >= 200 && xhr.status < 300)
        ? resolve(xhr.getResponseHeader("ETag")) : reject(new Error("PUT failed: " + xhr.status));
      xhr.onerror = () => reject(new Error("Network error during upload"));
      xhr.send(blob);
    });
  }

  async function uploadOne(file, extra) {
    if (!CAN_UPLOAD) return;
    const row = uploadRow(file.name);
    const meta = Object.assign(uploadMeta(extra), {
      filename: file.name,
      content_type: file.type || "application/octet-stream",
      size: file.size,
    });
    try {
      const multipart = file.size > MULTIPART_THRESHOLD;
      const init = await api("/api/media/uploads/initiate/", {
        method: "POST",
        json: Object.assign({ multipart }, meta),
      });

      if (init.mode === "direct") {
        await directUpload(file, extra, row);
      } else if (init.mode === "put") {
        await putWithProgress(init.url, file, file.type, (f) => row.set(f * 95));
        await api("/api/media/uploads/complete/", { method: "POST", json: { asset: init.asset } });
        row.set(100); row.done(true);
      } else if (init.mode === "multipart") {
        await uploadMultipart(file, init, row);
      }
      toast("Uploaded " + file.name, { kind: "ok" });
      loadGallery();
    } catch (e) {
      row.done(false);
      toast("Upload failed: " + (e.message || file.name), { kind: "error" });
    }
  }

  async function uploadMultipart(file, init, row) {
    const total = Math.ceil(file.size / (init.part_size || PART_SIZE));
    const size = init.part_size || PART_SIZE;
    const parts = [];
    try {
      for (let n = 1; n <= total; n++) {
        const blob = file.slice((n - 1) * size, Math.min(n * size, file.size));
        const signed = await api("/api/media/uploads/sign-part/", {
          json: { asset: init.asset, part_number: n },
        });
        const etag = await putWithProgress(signed.url, blob, null,
          (f) => row.set(((n - 1 + f) / total) * 95));
        parts.push({ PartNumber: n, ETag: (etag || "").replace(/"/g, "") });
      }
      await api("/api/media/uploads/complete/", { json: { asset: init.asset, parts } });
      row.set(100); row.done(true);
    } catch (e) {
      await api("/api/media/uploads/abort/", { json: { asset: init.asset } }).catch(() => {});
      throw e;
    }
  }

  async function directUpload(file, extra, row) {
    const fd = new FormData();
    const meta = uploadMeta(extra);
    Object.keys(meta).forEach((k) => fd.append(k, meta[k]));
    fd.append("filename", file.name);
    fd.append("content_type", file.type || "application/octet-stream");
    if (extra && extra.captured_with_camera) fd.append("captured_with_camera", "true");
    fd.append("file", file);
    row.set(40);
    await api("/api/media/uploads/direct/", { method: "POST", body: fd });
    row.set(100); row.done(true);
  }

  function uploadFiles(files, extra) {
    Array.prototype.forEach.call(files, (f) => uploadOne(f, extra));
  }

  // ---- Soft delete / restore ---------------------------------------------
  async function del(id) {
    try {
      await api("/api/media/assets/" + id + "/", { method: "DELETE" });
      loadGallery();
      toast("Media moved to trash.", {
        action: "Undo",
        onAction: async () => {
          await api("/api/media/assets/" + id + "/restore/", { method: "POST" }).catch(() => {});
          loadGallery();
        },
      });
    } catch (e) { toast("Delete failed.", { kind: "error" }); }
  }
  async function restore(id) {
    try {
      await api("/api/media/assets/" + id + "/restore/", { method: "POST" });
      loadGallery(); toast("Restored.", { kind: "ok" });
    } catch (e) { toast("Restore failed.", { kind: "error" }); }
  }

  // ---- Detail + versions modal -------------------------------------------
  const modalBack = $("#modal-back");
  let activeAsset = null;
  function closeModal() { modalBack.hidden = true; activeAsset = null; }

  async function openDetail(id) {
    const m = state.items.find((x) => String(x.id) === String(id));
    if (!m) return;
    activeAsset = m;
    $("#detail-title").textContent = m.title || m.original_filename || "Media";
    const preview = m.media_type === "image" && m.url
      ? `<img class="detail-img" src="${esc(m.url)}" alt="" />`
      : (m.media_type === "video" && m.url
        ? `<video class="detail-img" controls src="${esc(m.url)}"></video>`
        : `<div class="media-icon lg">${TYPE_ICON[m.media_type] || "📦"}</div>`);
    let versionsHtml = "";
    try {
      const chain = await api("/api/media/assets/" + id + "/versions/");
      if (chain && chain.length > 1) {
        versionsHtml = `<h4>Versions</h4><ul class="version-list">` + chain.map((v) =>
          `<li>v${v.version} · ${esc(fmtBytes(v.file_size))} · ${esc((v.created_at || "").slice(0, 10))}
            ${v.is_current ? '<span class="badge ok">current</span>' : ""}
            ${v.url ? `<a href="${esc(v.url)}" target="_blank" rel="noopener">open</a>` : ""}</li>`).join("") + `</ul>`;
      }
    } catch (e) { /* ignore */ }
    $("#detail-body").innerHTML = `${preview}
      <dl class="detail-meta">
        <div><dt>Type</dt><dd>${esc(m.media_type)} (${esc(m.mime_type || "")})</dd></div>
        <div><dt>Size</dt><dd>${esc(fmtBytes(m.file_size))}</dd></div>
        ${m.property_number ? `<div><dt>Property</dt><dd>#${esc(m.property_number)}${m.unit_number ? " / " + esc(m.unit_number) : ""}</dd></div>` : ""}
        ${m.caption ? `<div><dt>Caption</dt><dd>${esc(m.caption)}</dd></div>` : ""}
        <div><dt>Uploaded by</dt><dd>${esc(m.uploaded_by_name || "")}</dd></div>
        ${(m.tag_slugs || []).length ? `<div><dt>Tags</dt><dd>${(m.tag_slugs || []).map((t) => `<span class="badge">${esc(t)}</span>`).join(" ")}</dd></div>` : ""}
      </dl>
      ${m.url ? `<a class="btn-ghost" href="${esc(m.url)}" target="_blank" rel="noopener" download>Download original</a>` : ""}
      ${versionsHtml}`;
    $("#detail-newversion").hidden = !CAN_UPLOAD;
    modalBack.hidden = false;
  }

  // ---- Events -------------------------------------------------------------
  function bind() {
    let t;
    $("#search").addEventListener("input", () => { clearTimeout(t); t = setTimeout(loadGallery, 300); });
    $("#filter-property").addEventListener("change", () => { refreshUnitFilter(); loadGallery(); });
    $("#filter-unit").addEventListener("change", loadGallery);
    $("#filter-type").addEventListener("change", loadGallery);
    $("#filter-tag").addEventListener("change", loadGallery);
    $("#show-trash").addEventListener("change", (e) => { state.trash = e.target.checked; loadGallery(); });

    if (CAN_UPLOAD) {
      document.querySelectorAll("[data-upload-only]").forEach((el) => (el.hidden = false));
      $("#btn-upload").onclick = () => $("#file-input").click();
      $("#btn-capture").onclick = () => $("#camera-input").click();
      $("#file-input").addEventListener("change", (e) => { uploadFiles(e.target.files, {}); e.target.value = ""; });
      $("#camera-input").addEventListener("change", (e) => {
        uploadFiles(e.target.files, { captured_with_camera: true }); e.target.value = "";
      });
      // Drag & drop
      const app = $("#media-app");
      ["dragenter", "dragover"].forEach((ev) => app.addEventListener(ev, (e) => {
        e.preventDefault(); $("#dropzone").hidden = false;
      }));
      ["dragleave", "drop"].forEach((ev) => app.addEventListener(ev, (e) => {
        e.preventDefault();
        if (ev === "drop" && e.dataTransfer && e.dataTransfer.files.length) uploadFiles(e.dataTransfer.files, {});
        if (ev !== "dragover") $("#dropzone").hidden = true;
      }));
      $("#detail-newversion").onclick = () => {
        if (!activeAsset) return;
        const input = document.createElement("input");
        input.type = "file";
        input.onchange = () => { if (input.files.length) uploadOne(input.files[0], { replaces: activeAsset.id }); closeModal(); };
        input.click();
      };
    }

    panel.addEventListener("click", (e) => {
      const del = e.target.closest("[data-del]");
      if (del) { e.stopPropagation(); return void delConfirm(del.getAttribute("data-del")); }
      const res = e.target.closest("[data-restore]");
      if (res) { e.stopPropagation(); return void restore(res.getAttribute("data-restore")); }
      const open = e.target.closest("[data-open]");
      if (open) openDetail(open.getAttribute("data-open"));
    });
    $("#detail-close").onclick = closeModal;
    modalBack.addEventListener("click", (e) => { if (e.target === modalBack) closeModal(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeModal(); });
  }
  function delConfirm(id) { del(id); }

  // ---- Init ---------------------------------------------------------------
  loadFilters().then(loadGallery);
  bind();
})();
