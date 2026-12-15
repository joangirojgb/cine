// Sube VERSION (y el ?v= de app.js/app.css en index.html) en cada cambio.
const VERSION = "cine-v4";
const POSTERS = "cine-posters";
const BASE = ["./", "index.html", "app.css?v=4", "app.js?v=4", "manifest.webmanifest", "iconos/apple-touch-icon.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(VERSION).then(c => c.addAll(BASE)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys()
    .then(ks => Promise.all(ks.filter(k => k !== VERSION && k !== POSTERS).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin === location.origin) e.respondWith(redPrimero(req));
  else if (req.destination === "image") e.respondWith(cachePrimero(req));
});

// Código y datos: la red primero, sin caché HTTP; sin conexión, lo último guardado.
async function redPrimero(req) {
  const cache = await caches.open(VERSION);
  try {
    const r = await fetch(req, { cache: "no-cache" });
    if (r.ok) cache.put(req, r.clone());
    return r;
  } catch (err) {
    const g = await cache.match(req, { ignoreSearch: req.mode === "navigate" });
    if (g) return g;
    throw err;
  }
}

// Pósteres: la caché primero, en una caché aparte.
async function cachePrimero(req) {
  const cache = await caches.open(POSTERS);
  const g = await cache.match(req);
  if (g) return g;
  const r = await fetch(req);
  if (r.ok || r.type === "opaque") cache.put(req, r.clone());
  return r;
}
