// Оболочка: из кэша сразу, обновление в фоне (видно при следующем запуске).
// Тексты Библии: из кэша, если уже открывались или скачаны.
const SHELL = 'glas-shell-17', DATA = 'glas-data-2';
const FILES = ['./', 'app.css', 'app.js', 'scenes.js', 'store.js', 'pay.js', 'shop.js', 'faiths.js', 'pay.html', 'privacy.html', 'manifest.webmanifest', 'icons/icon.svg', 'icons/icon-192.png',
  'fonts/alegreya-cyrillic-wght-normal.woff2', 'fonts/alegreya-latin-wght-normal.woff2', 'fonts/golos-text-cyrillic-wght-normal.woff2', 'fonts/golos-text-latin-wght-normal.woff2'];
const TEXTS = ['data/index.json', 'data/feed.json', 'data/b/19.json'];

self.addEventListener('install', e => e.waitUntil((async () => {
  await (await caches.open(SHELL)).addAll(FILES.map(f => new Request(f, { cache: 'reload' })));
  await (await caches.open(DATA)).addAll(TEXTS);
  await self.skipWaiting();
})()));
self.addEventListener('activate', e => e.waitUntil((async () => {
  const old = (await caches.keys()).filter(k => k.startsWith('glas-') && k !== SHELL && k !== DATA);
  for (const k of old) await caches.delete(k);
  await self.clients.claim();
  // Вышла новая версия, а на экране старая: перезагружаем сразу, а не при следующем запуске. Без await: переход ждёт конца активации.
  if (old.some(k => k.startsWith('glas-shell-'))) for (const c of await self.clients.matchAll({ type: 'window' })) c.navigate?.(c.url).catch(() => {});
})()));
self.addEventListener('fetch', e => {
  const { request } = e, url = new URL(request.url);
  if (request.method !== 'GET' || url.origin !== location.origin) return;
  if (url.pathname.endsWith('.mp3')) return; // Safari просит звук частями, пусть качает сам
  const isData = url.pathname.includes('/data/');
  e.respondWith((async () => {
    const cache = await caches.open(isData ? DATA : SHELL);
    const hit = await cache.match(request, { ignoreSearch: true });
    if (hit && /\/data\/b\//.test(url.pathname)) return hit;
    const net = fetch(request).then(async r => { if (r.ok) await cache.put(request, r.clone()); return r; });
    if (!hit) return net;
    e.waitUntil(net.catch(() => {}));
    return hit;
  })());
});
