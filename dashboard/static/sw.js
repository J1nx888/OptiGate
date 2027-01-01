// OptiGate dashboard service worker.
//
// Served at /sw.js (not /static/sw.js -- see the dedicated Flask route in
// dashboard.py) so its default scope is the whole app, not just /static/.
//
// Nothing registers it any more: the classic interface did, for PWA
// installability (a registered service worker with a fetch handler); the
// admin app (spa/) doesn't. It is still served so a browser that installed
// the classic interface keeps a worker that does no harm. It never
// provided real offline use: this is an admin tool that approves/blocks a
// child's actual internet access, so serving a stale cached page while
// "offline" would be actively misleading, not a convenience. Every page
// and every form submission always goes to the network, no exceptions.
//
// Our own static assets (icons, the manifest) are network-FIRST, not
// cache-first: they change as the app is redeployed, and a cache-first
// strategy once silently served a stale stylesheet during development
// (caught by hand, not by a test -- there's no automated check for "does
// the deployed CSS match what's on disk"). Network-first always fetches
// the current version when online (the normal case for a LAN admin tool)
// and only falls back to whatever's cached if the network request itself
// fails, so there's no scenario where a real update goes unseen while the
// network is actually up.
// Bumped v2 -> v3 (2026-09-10): force every browser to fetch this file,
// install this worker (skipWaiting below makes it active immediately),
// and -- via the activate handler -- delete every older cache. Some
// browsers were still running a much earlier revision of this worker
// that cache-first'd whole PAGES, so a stale /report (missing a column
// that has in fact always been there) survived even Ctrl+Shift+R: the
// old worker kept serving its own cache and stayed the active worker
// until every tab closed. This revision, once active, only ever touches
// /static/ (see the fetch handler) and never a navigation.
// Bumped v3 -> v4 (2026-10-08, the internal planning notes): the classic pages now
// redirect to the new interface, so every browser should drop the classic
// stylesheet and script it cached and pick this worker up afresh.
// Bumped v4 -> v5 (the internal planning notes): that stylesheet and script are deleted.
// They must leave STATIC_ASSETS too: cache.addAll() fails the whole
// install on a single 404, which would leave every browser on v4 for good.
// (The admin app's own files live under /app/assets/, content-hashed and
// served immutable, so this worker doesn't need to cache them.)
const CACHE = "pp-static-v5";
const STATIC_ASSETS = [
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(STATIC_ASSETS)));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (url.origin === self.location.origin && url.pathname.startsWith("/static/")) {
    event.respondWith(
      fetch(event.request)
        .then((response) => {
          const copy = response.clone();
          caches.open(CACHE).then((cache) => cache.put(event.request, copy));
          return response;
        })
        .catch(() => caches.match(event.request))
    );
  }
  // Everything else (every page, every POST) is left to the browser's
  // normal network handling -- deliberately no offline fallback.
});
