/* Starter service worker — installability, offline shell, notifications. */
const CACHE = 'starter-shell-v1'
const SHELL = '/'

self.addEventListener('install', () => {
  self.skipWaiting()
})

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      const keys = await caches.keys()
      await Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k)))
      await self.clients.claim()
    })(),
  )
})

self.addEventListener('fetch', (event) => {
  const req = event.request
  if (req.method !== 'GET') return
  const url = new URL(req.url)
  if (url.origin !== self.location.origin) return
  if (url.pathname.startsWith('/api/')) return // API is always live
  if (req.mode !== 'navigate') return // let assets flow normally
  // network-first for pages, cached shell when offline
  event.respondWith(
    fetch(req)
      .then((res) => {
        const copy = res.clone()
        caches.open(CACHE).then((c) => c.put(SHELL, copy))
        return res
      })
      .catch(async () => (await caches.match(SHELL)) || new Response('Offline — open Starter once online to install the offline shell.', { status: 503, headers: { 'content-type': 'text/plain' } })),
  )
})

self.addEventListener('push', (event) => {
  let data = {}
  try {
    data = event.data ? event.data.json() : {}
  } catch {
    data = { body: event.data ? event.data.text() : '' }
  }
  event.waitUntil(
    self.registration.showNotification(data.title || 'Starter', {
      body: data.body || '',
      icon: '/icon-192.png',
      badge: '/icon-192.png',
      tag: data.tag || 'starter-notification',
      data: { url: data.url || '/' },
    }),
  )
})

self.addEventListener('notificationclick', (event) => {
  event.notification.close()
  const target = (event.notification.data && event.notification.data.url) || '/'
  event.waitUntil(
    (async () => {
      const list = await self.clients.matchAll({ type: 'window', includeUncontrolled: true })
      for (const client of list) {
        if ('focus' in client) {
          try {
            await client.navigate(new URL(target, self.location.origin).href)
          } catch {
            /* ignore */
          }
          return client.focus()
        }
      }
      return self.clients.openWindow(target)
    })(),
  )
})
