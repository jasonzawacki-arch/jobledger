// Keeps the app shell available when the server is briefly unreachable. Data (/api) is never cached.
const CACHE = 'jobledger-shell-__V__';
self.addEventListener('install', (e) => { e.waitUntil(caches.open(CACHE).then((c) => c.add('/')).then(() => self.skipWaiting())); });
self.addEventListener('activate', (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== CACHE).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', (e) => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin || u.pathname.startsWith('/api/')) return;
  if (e.request.mode === 'navigate') {
    // Only a successful '/' document refreshes the offline shell. A 404 ('UI not built'), a 5xx or a
    // proxy error page must never replace it, and no other navigation path may overwrite it either.
    e.respondWith(fetch(e.request).then((r) => {
      if (r.ok && u.pathname === '/') { const copy = r.clone(); caches.open(CACHE).then((c) => c.put('/', copy)); }
      return r;
    }).catch(() => caches.match('/')));
  }
});
