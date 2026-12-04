// Phone app: keeps the whole app available offline. All data lives in the page (IndexedDB), so caching the
// app's own files is enough. New versions are picked up on the next launch after they finish downloading.
const CACHE = 'jobledger-app-__V__';
const FILES = ['./', './index.html', './manifest.webmanifest', './icon-192.png', './icon-512.png', './icon-maskable-512.png'];
// Each file is cached on its own, so one missing icon (a 404 after a bad deploy) does not reject the whole install.
// index.html is the only required file: if it cannot be cached, install fails and the old worker keeps serving.
self.addEventListener('install', (e) => {
  e.waitUntil(caches.open(CACHE)
    .then((c) => Promise.all(FILES.map((f) => c.add(f).catch((err) => { if (f === './index.html') throw err; }))))
    .then(() => self.skipWaiting()));
});
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k.startsWith('jobledger-app-') && k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin) return;
  if (e.request.mode === 'navigate') {
    // Only the app itself is kept offline; other pages on the site (like the demo) are left alone.
    const root = new URL('./', self.registration.scope).pathname;
    if (u.pathname !== root && u.pathname !== root + 'index.html') return;
    // Network first so updates arrive, but never wait on a stalled connection: race the fetch against
    // three seconds and answer from the saved copy if the network is slower. A late response still
    // refreshes the cache for the next launch, but is never served to the page that got the saved copy.
    const network = fetch(e.request).then((r) => { if (r.ok) { const copy = r.clone(); caches.open(CACHE).then((c) => c.put('./index.html', copy)); } return r; });
    let timer;
    const timeout = new Promise((resolve) => { timer = setTimeout(() => resolve(null), 3000); });
    e.respondWith(Promise.race([network.catch(() => null), timeout]).then((r) => {
      clearTimeout(timer);
      if (r) return r;
      return caches.match('./index.html').then((r) => r || caches.match('./'));
    }));
    return;
  }
  // Assets come from the install list or the network. A miss while offline fails cleanly as a network error
  // instead of rejecting out of respondWith, and live responses are never added, so the cache stays bounded.
  e.respondWith(caches.match(e.request).then((r) => r || fetch(e.request)).catch(() => Response.error()));
});
