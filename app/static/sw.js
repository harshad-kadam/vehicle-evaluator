const CACHE_NAME = "gaadicheck-v7";
const CORE_ASSETS = [
  "/",
  "/static/styles.css",
  "/static/js/constants.js",
  "/static/js/utils.js",
  "/static/js/api.js",
  "/static/js/store.js",
  "/static/js/views/savedView.js",
  "/static/js/views/scanView.js",
  "/static/js/views/stepsView.js",
  "/static/js/views/costView.js",
  "/static/js/main.js",
  "/manifest.json",
  "/static/icons/icon-192.png",
  "/static/icons/icon-512.png",
  "/api/config?lang=en",
  "/api/config?lang=hi"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(CORE_ASSETS)).catch(() => {})
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin === self.location.origin) {
    // Network-first so code updates appear immediately, falling back to cache when offline
    event.respondWith(
      fetch(req)
        .then((res) => {
          if (res.ok) {
            const copy = res.clone();
            caches.open(CACHE_NAME).then((c) => c.put(req, copy));
          }
          return res;
        })
        .catch(() => caches.match(req))
    );
  }
});
