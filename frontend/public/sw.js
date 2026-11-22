/*
 * Keeps the driver app on the phone so it opens without signal. Pages: from the network when there is signal (so
 * updates arrive), otherwise the copy kept here. Built files (/assets, named by their content): kept once fetched.
 * Requests to /api are never kept here; the app keeps its own copy of the route and an outbox of changes.
 */
const CACHE = "coldchain-driver-v1";

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((c) => c.addAll(["/", "/favicon.svg"])));
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});

/**
 * After a new version of the app is put online, the files of the old one are never needed again. When the page names
 * other main files than last time, every kept file it does not name is dropped; the new version's screens are kept again
 * as they are opened. Without this the phone would keep every old version for ever.
 */
const BUILD = "/__build";
async function prune(cache, page) {
  const named = [...new Set(page.match(/\/assets\/[^"'\s>]+/g) || [])].sort();
  const before = await cache.match(BUILD).then((r) => (r ? r.json() : null)).catch(() => null);
  if (before && JSON.stringify(before) === JSON.stringify(named)) return;
  await cache.put(BUILD, new Response(JSON.stringify(named), { headers: { "Content-Type": "application/json" } }));
  if (!before) return;  // the first time: nothing to compare with yet
  const keep = new Set(named);
  for (const req of await cache.keys()) {
    const path = new URL(req.url).pathname;
    if (path.startsWith("/assets/") && !keep.has(path)) await cache.delete(req);
  }
}

self.addEventListener("fetch", (event) => {
  const url = new URL(event.request.url);
  if (event.request.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;
  if (event.request.mode === "navigate") {
    event.respondWith(
      fetch(event.request)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            event.waitUntil(caches.open(CACHE).then((c) => c.put("/", copy.clone()).then(() => copy.text()).then((page) => prune(c, page))));
          }
          return res;
        })
        .catch(() => caches.match("/")),
    );
    return;
  }
  if (url.pathname.startsWith("/assets/")) {
    event.respondWith(
      caches.match(event.request).then((hit) => hit || fetch(event.request).then((res) => {
        if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(event.request, copy)); }
        return res;
      })),
    );
  }
});
