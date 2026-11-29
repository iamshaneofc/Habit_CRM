/* Habit CRM service worker (served from /sw.js so its scope is the whole site).
 *
 *  - App shell (CSS/JS/icons) is precached and refreshed in the background.
 *  - The three main pages are network-first with an offline fallback to the last copy.
 *  - API responses are NEVER cached (user data) and the page cache is wiped on sign-in/out so one
 *    person's cached dashboard can't be shown to the next person on a shared device.
 *  - Offline check-ins are queued by static/js/pwa.js (IndexedDB) and replayed when back online.
 */
const VERSION = "v1";
const STATIC_CACHE = `habitcrm-static-${VERSION}`;
const PAGE_CACHE = `habitcrm-pages-${VERSION}`;

const PRECACHE = [
  "/offline",
  "/static/css/style.css",
  "/static/css/auth.css",
  "/static/js/app.js",
  "/static/js/pwa.js",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
  "/manifest.webmanifest",
];
const CACHEABLE_PAGES = new Set(["/", "/monthly", "/notes"]);
// Requests that mean "the signed-in user changed": drop cached pages.
const SESSION_CHANGING = [
  "/logout", "/demo-login", "/api/auth/logout", "/api/auth/logout-all", "/api/auth/login",
  "/api/auth/register", "/api/auth/demo-login", "/api/account/delete",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(STATIC_CACHE)
      .then((cache) => cache.addAll(PRECACHE))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys()
      .then((keys) => Promise.all(
        keys.filter((k) => k.startsWith("habitcrm-") && k !== STATIC_CACHE && k !== PAGE_CACHE)
            .map((k) => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "CLEAR_PAGES") event.waitUntil(caches.delete(PAGE_CACHE));
  if (event.data && event.data.type === "SKIP_WAITING") self.skipWaiting();
});

function isSessionChanging(url) {
  return SESSION_CHANGING.some((p) => url.pathname === p);
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;  // fonts, CDNs: leave to the browser

  if (isSessionChanging(url)) {
    event.waitUntil(caches.delete(PAGE_CACHE));
    return;  // pass straight through to the network
  }
  if (request.method !== "GET") return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/health")) return;  // never cache user data

  // Page navigations: network first, fall back to the last good copy, then the offline page.
  if (request.mode === "navigate") {
    event.respondWith((async () => {
      try {
        const response = await fetch(request);
        // Cache only genuine, un-redirected pages (a redirect to /login means "not signed in").
        if (response.ok && !response.redirected && CACHEABLE_PAGES.has(url.pathname)) {
          const copy = response.clone();
          event.waitUntil(caches.open(PAGE_CACHE).then((c) => c.put(request, copy)));
        }
        return response;
      } catch (err) {
        const cached = await caches.match(request, { cacheName: PAGE_CACHE, ignoreSearch: true });
        return cached || (await caches.match("/offline")) || Response.error();
      }
    })());
    return;
  }

  // Static assets: stale-while-revalidate.
  if (url.pathname.startsWith("/static/") || url.pathname === "/manifest.webmanifest") {
    event.respondWith((async () => {
      const cache = await caches.open(STATIC_CACHE);
      const cached = await cache.match(request, { ignoreSearch: true });
      const refresh = fetch(request).then((response) => {
        if (response.ok) cache.put(request, response.clone());
        return response;
      }).catch(() => cached);
      return cached || refresh;
    })());
  }
});
