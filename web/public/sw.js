// SERVICE WORKER: a small helper the browser runs in the background for the installed phone app.
// It keeps a copy of the app's own files (not the API's answers), so the app opens instantly and still shows its
// screens when the connection drops. Prices, stock and orders always come fresh from the API.
const CACHE = "urban-tandoor-v3";
const SHELL = ["/", "/manifest.webmanifest", "/icons/icon.svg", "/icons/icon-192.png"];

// On install: save the page, the icons and the built JavaScript/CSS the page names (their names change every build).
self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(CACHE);
    await cache.addAll(SHELL);
    const html = await (await fetch("/", { cache: "no-store" })).text();
    const built = [...html.matchAll(/(?:src|href)="(\/assets\/[^"]+)"/g)].map((m) => m[1]);
    await cache.addAll(built);
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {           // delete copies made by older versions
  event.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== self.location.origin) return;   // the API: always the network

  if (request.mode === "navigate") {                       // the page itself: newest first, the saved copy offline
    event.respondWith(fetch(request)
      .then((response) => {
        const copy = response.clone();                     // copy BEFORE the browser starts reading it
        caches.open(CACHE).then((c) => c.put("/", copy));
        return response;
      })
      .catch(() => caches.match("/")));
    return;
  }
  // Built files have a fingerprint in their name (index-3fa2c.js), so a saved copy is always right: use it first.
  event.respondWith(caches.match(request).then((saved) => saved || fetch(request).then((response) => {
    if (response.ok) {
      const copy = response.clone();
      caches.open(CACHE).then((c) => c.put(request, copy));
    }
    return response;
  })));
});
