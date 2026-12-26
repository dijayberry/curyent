var CACHE_NAME = 'curyent-static-v3';
var STATIC_ASSETS = [
    '/static/manifest.json',
    '/static/css/pwa.css',
    '/static/js/pwa.js',
    '/static/icons/curyent-192.png',
    '/static/icons/curyent-512.png',
    '/logo.png'
];
var CACHEABLE_ASSETS = new Set(STATIC_ASSETS);

self.addEventListener('install', function (event) {
    event.waitUntil(
        caches.open(CACHE_NAME).then(function (cache) {
            return cache.addAll(STATIC_ASSETS);
        }).then(function () {
            return self.skipWaiting();
        })
    );
});

self.addEventListener('activate', function (event) {
    event.waitUntil(
        caches.keys().then(function (cacheNames) {
            return Promise.all(cacheNames.map(function (cacheName) {
                if (cacheName.indexOf('curyent-static-') === 0 && cacheName !== CACHE_NAME) {
                    return caches.delete(cacheName);
                }
            }));
        }).then(function () {
            return self.clients.claim();
        })
    );
});

self.addEventListener('fetch', function (event) {
    var requestUrl = new URL(event.request.url);
    if (event.request.method !== 'GET' || requestUrl.origin !== self.location.origin ||
        !CACHEABLE_ASSETS.has(requestUrl.pathname)) {
        return;
    }

    event.respondWith(
        caches.match(event.request).then(function (cachedResponse) {
            return cachedResponse || fetch(event.request).then(function (networkResponse) {
                if (networkResponse.ok) {
                    var responseCopy = networkResponse.clone();
                    caches.open(CACHE_NAME).then(function (cache) {
                        cache.put(event.request, responseCopy);
                    });
                }
                return networkResponse;
            });
        })
    );
});