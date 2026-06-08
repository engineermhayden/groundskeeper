/*
 * Groundskeeper™, role-specific "Today" dashboard (Step 16).
 * Fetches /api/today/ and renders an at-a-glance, role-aware summary with
 * skeleton loading, empty + error states, and quick actions.
 */
(function () {
  "use strict";

  const $ = (s, r) => (r || document).querySelector(s);
  const mount = $("#today");
  if (!mount) return;

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, (c) =>
      ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c])
    );
  }

  function skeleton() {
    let cards = "";
    for (let i = 0; i < 4; i++) {
      cards +=
        '<div class="today-card"><div class="skel skel-line lg"></div>' +
        '<div class="skel skel-line"></div><div class="skel skel-line"></div>' +
        '<div class="skel skel-line sm"></div></div>';
    }
    mount.innerHTML =
      '<div class="today-hero"><div class="skel skel-line lg" style="max-width:18rem"></div>' +
      '<div class="skel skel-line" style="max-width:24rem"></div></div>' +
      '<div class="today-stats">' +
      Array.from({ length: 4 }).map(() => '<div class="today-stat skel-stat"><div class="skel skel-line sm"></div><div class="skel skel-line lg"></div></div>').join("") +
      "</div>" +
      '<div class="today-grid">' + cards + "</div>";
  }

  function errorState(retry) {
    mount.innerHTML =
      '<div class="state-panel error" role="alert">' +
      '<p>We couldn\u2019t load your dashboard.</p>' +
      '<button type="button" class="btn-ghost" id="today-retry">Retry</button></div>';
    const btn = $("#today-retry");
    if (btn) btn.addEventListener("click", retry);
  }

  function statTone(s) {
    return s.tone === "warn" ? " is-warn" : "";
  }

  function renderStats(stats) {
    if (!stats || !stats.length) return "";
    return (
      '<div class="today-stats">' +
      stats
        .map(
          (s) =>
            '<div class="today-stat' + statTone(s) + '">' +
            '<span class="today-stat-icon" aria-hidden="true">' + esc(s.icon || "•") + "</span>" +
            '<span class="today-stat-value">' + esc(s.value) + "</span>" +
            '<span class="today-stat-label">' + esc(s.label) + "</span>" +
            "</div>"
        )
        .join("") +
      "</div>"
    );
  }

  function renderWorkOrders(card) {
    if (!card.items || !card.items.length) return '<p class="today-empty">' + esc(card.empty) + "</p>";
    return (
      '<ul class="today-list">' +
      card.items
        .map((w) => {
          const chip = w.status
            ? '<span class="today-chip"' + (w.status_color ? ' style="--chip:' + esc(w.status_color) + '"' : "") + ">" + esc(w.status) + "</span>"
            : "";
          const over = w.overdue ? '<span class="today-badge warn">Overdue</span>' : "";
          const due = w.due_at ? '<span class="today-meta">Due ' + esc(w.due_at.slice(0, 10)) + "</span>" : "";
          return (
            '<li><a class="today-row" href="' + esc(w.url) + '">' +
            '<span class="today-row-main"><strong>' + esc(w.number) + "</strong> " + esc(w.title) + "</span>" +
            '<span class="today-row-meta">' + chip + over + (w.property ? '<span class="today-meta">#' + esc(w.property) + "</span>" : "") + due + "</span>" +
            "</a></li>"
          );
        })
        .join("") +
      "</ul>"
    );
  }

  function renderApprovals(card) {
    const rows = (card.items || []).filter((i) => i.value > 0);
    if (!rows.length) return '<p class="today-empty">' + esc(card.empty) + "</p>";
    return (
      '<ul class="today-list">' +
      rows
        .map(
          (i) =>
            '<li><a class="today-row" href="' + esc(i.href) + '">' +
            '<span class="today-row-main">' + esc(i.label) + "</span>" +
            '<span class="today-badge warn">' + esc(i.value) + "</span></a></li>"
        )
        .join("") +
      "</ul>"
    );
  }

  function renderStatGrid(card) {
    if (!card.items || !card.items.length) return '<p class="today-empty">' + esc(card.empty) + "</p>";
    return (
      '<div class="today-minigrid">' +
      card.items
        .map(
          (i) =>
            '<a class="today-mini" href="' + esc(i.href) + '">' +
            '<span class="today-mini-value">' + esc(i.value) + "</span>" +
            '<span class="today-mini-label">' + esc(i.label) + "</span></a>"
        )
        .join("") +
      "</div>"
    );
  }

  function renderShift(card) {
    if (card.open_shift) {
      const since = card.open_shift.clock_in_at ? card.open_shift.clock_in_at.slice(11, 16) : "";
      return (
        '<div class="today-shift on"><span class="today-shift-dot" aria-hidden="true"></span>' +
        "<div><strong>Clocked in</strong>" +
        (since ? '<span class="today-meta"> since ' + esc(since) + "</span>" : "") +
        (card.open_shift.property ? '<span class="today-meta"> · #' + esc(card.open_shift.property) + "</span>" : "") +
        '</div><a class="btn-ghost btn-xs" href="/app/time/">Clock out</a></div>'
      );
    }
    return (
      '<div class="today-shift off"><span class="today-shift-dot" aria-hidden="true"></span>' +
      '<div><strong>Clocked out</strong></div>' +
      '<a class="btn-primary btn-xs" href="/app/time/">Clock in</a></div>'
    );
  }

  function renderCard(card) {
    let body;
    if (card.kind === "work_orders") body = renderWorkOrders(card);
    else if (card.kind === "approvals") body = renderApprovals(card);
    else if (card.kind === "stat_grid") body = renderStatGrid(card);
    else if (card.kind === "shift") body = renderShift(card);
    else body = '<p class="today-empty">' + esc(card.empty || "Nothing here yet.") + "</p>";

    const link = card.link
      ? '<a class="today-card-link" href="' + esc(card.link.href) + '">' + esc(card.link.label) + " →</a>"
      : "";
    return (
      '<section class="today-card" aria-label="' + esc(card.title) + '">' +
      '<header class="today-card-head"><h2>' + esc(card.title) + "</h2>" +
      (card.subtitle ? '<p>' + esc(card.subtitle) + "</p>" : "") + "</header>" +
      '<div class="today-card-body">' + body + "</div>" +
      (link ? '<footer class="today-card-foot">' + link + "</footer>" : "") +
      "</section>"
    );
  }

  function renderActions(actions) {
    if (!actions || !actions.length) return "";
    return (
      '<nav class="today-actions" aria-label="Quick actions">' +
      actions
        .map(
          (a) =>
            '<a class="today-action" href="' + esc(a.href) + '">' +
            '<span class="today-action-icon" aria-hidden="true">' + esc(a.icon || "→") + "</span>" +
            "<span>" + esc(a.label) + "</span></a>"
        )
        .join("") +
      "</nav>"
    );
  }

  function render(data) {
    const hero =
      '<header class="today-hero"><div>' +
      '<p class="today-eyebrow">' + esc(data.date) + " · " + esc(data.role) +
      (data.organization ? " · " + esc(data.organization) : "") + "</p>" +
      "<h1>" + esc(data.greeting) + ", " + esc((data.name || "").split("@")[0]) + "</h1>" +
      "</div></header>";

    const cards = (data.cards || []).map(renderCard).join("");
    mount.innerHTML =
      hero +
      renderActions(data.actions) +
      renderStats(data.stats) +
      '<div class="today-grid">' + cards + "</div>";
  }

  function load() {
    skeleton();
    fetch("/api/today/", { headers: { Accept: "application/json" }, credentials: "same-origin" })
      .then((r) => {
        if (!r.ok) throw new Error("HTTP " + r.status);
        return r.json();
      })
      .then(render)
      .catch(() => errorState(load));
  }

  load();
})();
