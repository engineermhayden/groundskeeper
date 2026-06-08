{% load static %}/*
 * Groundskeeper™ service worker (Step 16).
 * Served from the site root (/sw.js) so its scope is the whole origin.
 *
 * Strategy:
 *   - Precache the app shell + offline fallback on install.
 *   - HTML navigations: network-first, fall back to cache, then /offline/.
 *   - Static assets (CSS/JS/icons): stale-while-revalidate.
 *   - API + WebSocket + non-GET: always network (never cached).
 */
const VERSION = "gk-v19-4";
const SHELL_CACHE = "gk-shell-" + VERSION;
const ASSET_CACHE = "gk-assets-" + VERSION;

const SHELL = [
  "/offline/",
  "{% static 'css/app.css' %}",
  "{% static 'js/theme.js' %}",
  "{% static 'js/pwa.js' %}",
  "{% static 'icons/groundhog.svg' %}",
  "/static/manifest.webmanifest",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys.filter((k) => k !== SHELL_CACHE && k !== ASSET_CACHE).map((k) => caches.delete(k))
      )
    ).then(() => self.clients.claim())
  );
});

function isStaticAsset(url) {
  return url.pathname.startsWith("/static/");
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Never cache API or realtime traffic.
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/ws/")) return;

  // App-shell / navigations: network-first with offline fallback.
  if (req.mode === "navigate" || (req.headers.get("accept") || "").includes("text/html")) {
    event.respondWith(
      fetch(req)
        .then((res) => {
          const copy = res.clone();
          caches.open(SHELL_CACHE).then((c) => c.put(req, copy)).catch(() => {});
          return res;
        })
        .catch(() => caches.match(req).then((hit) => hit || caches.match("/offline/")))
    );
    return;
  }

  // Static assets: stale-while-revalidate.
  if (isStaticAsset(url)) {
    event.respondWith(
      caches.open(ASSET_CACHE).then((cache) =>
        cache.match(req).then((cached) => {
          const network = fetch(req)
            .then((res) => {
              if (res && res.status === 200) cache.put(req, res.clone());
              return res;
            })
            .catch(() => cached);
          return cached || network;
        })
      )
    );
  }
});

self.addEventListener("message", (event) => {
  if (event.data === "skipWaiting") self.skipWaiting();
});
