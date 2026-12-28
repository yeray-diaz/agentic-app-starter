/**
 * Browser Web Push helpers for opt-in reminders.
 *
 * Requires a secure context (HTTPS/localhost), a service worker and PushManager. On iOS/iPadOS
 * web push only works after the PWA is added to the Home Screen. Every failure is surfaced as a
 * readable Error so Settings can explain what to do next.
 */

import { notificationSupport, requestNotificationPermission, type NotificationPermissionState } from './notifications'

export type PushSupport = { supported: boolean; reason?: string }

export function pushSupport(): PushSupport {
  if (typeof window === 'undefined' || typeof navigator === 'undefined') return { supported: false, reason: 'unavailable' }
  if (!('serviceWorker' in navigator)) return { supported: false, reason: 'This browser has no service worker support.' }
  if (!('PushManager' in window)) return { supported: false, reason: 'This browser does not support Web Push. On iPhone/iPad, add Starter to your Home Screen first.' }
  if (!notificationSupport().supported) return { supported: false, reason: 'This browser has no Notification API.' }
  return { supported: true }
}

export function urlBase64ToUint8Array(base64String: string): Uint8Array<ArrayBuffer> {
  const padding = '='.repeat((4 - (base64String.length % 4)) % 4)
  const base64 = (base64String + padding).replace(/-/g, '+').replace(/_/g, '/')
  const raw = atob(base64)
  const out = new Uint8Array(new ArrayBuffer(raw.length))
  for (let i = 0; i < raw.length; i++) out[i] = raw.charCodeAt(i)
  return out
}

function withTimeout<T>(p: Promise<T>, ms: number): Promise<T | null> {
  return new Promise((resolve) => {
    let done = false
    const timer = setTimeout(() => {
      if (!done) {
        done = true
        resolve(null)
      }
    }, ms)
    p.then((v) => {
      if (!done) {
        done = true
        clearTimeout(timer)
        resolve(v)
      }
    }).catch(() => {
      if (!done) {
        done = true
        clearTimeout(timer)
        resolve(null)
      }
    })
  })
}

async function readyRegistration(): Promise<ServiceWorkerRegistration> {
  if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) throw new Error('Service workers are not supported in this browser.')
  let reg = await withTimeout(navigator.serviceWorker.getRegistration(), 1500)
  if (!reg) {
    try {
      reg = await withTimeout(navigator.serviceWorker.register('/sw.js'), 3000)
    } catch {
      reg = null
    }
  }
  if (!reg) {
    const ready = await withTimeout(navigator.serviceWorker.ready, 4000)
    if (ready) return ready
    throw new Error('Service worker is not ready yet — reload the page and try again.')
  }
  if (!reg.active) {
    const ready = await withTimeout(navigator.serviceWorker.ready, 4000)
    if (ready) return ready
  }
  return reg
}

export async function currentPushSubscription(): Promise<PushSubscription | null> {
  if (!pushSupport().supported) return null
  try {
    const reg = await readyRegistration()
    return await reg.pushManager.getSubscription()
  } catch {
    return null
  }
}

export type PushSubscriptionPayload = { endpoint: string; keys: { p256dh: string; auth: string }; expirationTime?: number | null }

export async function subscribeForPush(publicKey: string): Promise<PushSubscriptionPayload> {
  const support = pushSupport()
  if (!support.supported) throw new Error(support.reason || 'Web Push is not supported in this browser.')
  if (!publicKey) throw new Error('Server push public key is missing.')
  const reg = await readyRegistration()
  let sub = await reg.pushManager.getSubscription()
  if (!sub) {
    sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: urlBase64ToUint8Array(publicKey) })
  }
  const json = sub.toJSON()
  const p256dh = json.keys?.p256dh || ''
  const auth = json.keys?.auth || ''
  if (!json.endpoint || !p256dh || !auth) throw new Error('Browser returned an incomplete push subscription — try reloading and enabling again.')
  return { endpoint: json.endpoint, keys: { p256dh, auth }, expirationTime: json.expirationTime ?? null }
}

export async function unsubscribeFromPush(): Promise<string | null> {
  if (!pushSupport().supported) return null
  try {
    const reg = await readyRegistration()
    const sub = await reg.pushManager.getSubscription()
    if (!sub) return null
    const endpoint = sub.endpoint
    await sub.unsubscribe().catch(() => false)
    return endpoint
  } catch {
    return null
  }
}

export async function enablePushPermission(): Promise<NotificationPermissionState> {
  if (notificationSupport().permission === 'default') return requestNotificationPermission()
  return notificationSupport().permission
}
