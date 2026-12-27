var CACHE_NAME = 'curyent-static-v6';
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

function updateAppBadge(unreadCount) {
    if (!self.navigator || !isFinite(unreadCount) || unreadCount < 0) {
        return Promise.resolve();
    }

    var badgeUpdate = Promise.resolve();
    if (unreadCount === 0 && typeof self.navigator.clearAppBadge === 'function') {
        badgeUpdate = self.navigator.clearAppBadge();
    } else if (unreadCount > 0 && typeof self.navigator.setAppBadge === 'function') {
        badgeUpdate = self.navigator.setAppBadge(Math.floor(unreadCount));
    }
    return Promise.resolve(badgeUpdate).catch(function () {});
}

self.addEventListener('push', function (event) {
    var notification = {};
    try {
        notification = event.data ? event.data.json() : {};
    } catch (error) {
        notification = { body: event.data ? event.data.text() : '' };
    }

    var title = notification.title || 'CURYENT notification';
    var options = {
        body: notification.body || 'You have a new update.',
        icon: '/static/icons/curyent-192.png',
        badge: '/static/icons/curyent-192.png',
        tag: 'curyent-notification-' + (notification.id || Date.now()),
        data: { url: notification.url || '/notifications' }
    };

    var tasks = [self.registration.showNotification(title, options)];
    if (notification.unread_count !== undefined) {
        tasks.push(updateAppBadge(Number(notification.unread_count)));
    }
    event.waitUntil(Promise.all(tasks));
});

self.addEventListener('notificationclick', function (event) {
    event.notification.close();
    var targetUrl = new URL(event.notification.data && event.notification.data.url || '/notifications', self.location.origin);
    if (targetUrl.origin !== self.location.origin) {
        targetUrl = new URL('/notifications', self.location.origin);
    }

    event.waitUntil(
        self.clients.matchAll({ type: 'window', includeUncontrolled: true }).then(function (windowClients) {
            for (var index = 0; index < windowClients.length; index += 1) {
                var client = windowClients[index];
                if (new URL(client.url).origin === self.location.origin) {
                    return client.navigate(targetUrl.href).then(function (focusedClient) {
                        return focusedClient.focus();
                    });
                }
            }
            return self.clients.openWindow(targetUrl.href);
        })
    );
});