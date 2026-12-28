/**
 * System notification helpers with graceful degradation.
 *
 * 1. If the browser supports Notification and permission is granted, try the
 *    service worker (stable icon/click handling), registering it on demand.
 * 2. Fall back to the window `Notification` constructor.
 * 3. Never hang: every SW promise is raced against a short timeout.
 * Callers get a structured result so the UI can explain *why* nothing appeared.
 */

export type NotificationPermissionState = NotificationPermission | 'unsupported'
export type NotifyResult = { ok: boolean; via?: 'service-worker' | 'window'; reason?: string }

export function notificationSupport(): { supported: boolean; permission: NotificationPermissionState } {
  if (typeof window === 'undefined' || !('Notification' in window)) return { supported: false, permission: 'unsupported' }
  return { supported: true, permission: Notification.permission }
}

export async function requestNotificationPermission(): Promise<NotificationPermissionState> {
  const s = notificationSupport()
  if (!s.supported) return 'unsupported'
  try {
    const res = await Notification.requestPermission()
    return res
  } catch {
    return Notification.permission
  }
}

export async function serviceWorkerStatus(): Promise<'active' | 'none'> {
  if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return 'none'
  try {
    const reg = await withTimeout(navigator.serviceWorker.getRegistration(), 1500)
    return reg?.active ? 'active' : 'none'
  } catch {
    return 'none'
  }
}

function withTimeout<T>(p: Promise<T>, ms: number): Promise<T | null> {
  return new Promise((resolve) => {
    let settled = false
    const timer = setTimeout(() => {
      if (!settled) {
        settled = true
        resolve(null)
      }
    }, ms)
    p.then((v) => {
      if (!settled) {
        settled = true
        clearTimeout(timer)
        resolve(v)
      }
    }).catch(() => {
      if (!settled) {
        settled = true
        clearTimeout(timer)
        resolve(null)
      }
    })
  })
}

async function swRegistration(): Promise<ServiceWorkerRegistration | null> {
  if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return null
  try {
    const existing = await withTimeout(navigator.serviceWorker.getRegistration(), 1500)
    if (existing) return existing
    const reg = await withTimeout(navigator.serviceWorker.register('/sw.js'), 2500)
    return reg ?? null
  } catch {
    return null
  }
}

export async function sendSystemNotification(n: { title: string; body: string; url?: string; tag?: string }): Promise<NotifyResult> {
  const s = notificationSupport()
  if (!s.supported) return { ok: false, reason: 'unsupported' }
  if (Notification.permission !== 'granted') return { ok: false, reason: 'not-granted' }
  const options = {
    body: n.body,
    icon: '/icon-192.png',
    badge: '/icon-192.png',
    tag: n.tag || 'starter-notification',
    data: { url: n.url || '/' },
  } as NotificationOptions
  const reg = await swRegistration()
  if (reg && typeof reg.showNotification === 'function') {
    try {
      await reg.showNotification(n.title, options)
      return { ok: true, via: 'service-worker' }
    } catch {
      /* fall through to window notification */
    }
  }
  try {
    new Notification(n.title, options)
    return { ok: true, via: 'window' }
  } catch (e) {
    return { ok: false, reason: String(e) }
  }
}
