// Ristretto's service worker: the page itself opens even when the Umbrel is slow to answer; the wallet's data never
// goes in a cache (every /api/ request goes to the network, and fails plainly when it cannot be reached).
const CACHE = 'ristretto-shell-v1.2.0';
const SHELL = ['./', 'index.html', 'app.css', 'app.js', 'vendor/qrcode.js', 'icon.svg', 'icon-192.png',
  'fonts/archivo.woff2', 'fonts/archivo-ext.woff2', 'fonts/plexmono-400.woff2', 'fonts/plexmono-500.woff2'];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const u = new URL(e.request.url);
  if (e.request.method !== 'GET' || u.origin !== location.origin || u.pathname.includes('/api/')) return;
  // the network first, so a new version shows at once; the cache only when the network does not answer
  e.respondWith(fetch(e.request).then(r => {
    if (r.ok) { const copy = r.clone(); caches.open(CACHE).then(c => c.put(e.request, copy)); }
    return r;
  }).catch(() => caches.match(e.request).then(r => r || caches.match('index.html'))));
});
