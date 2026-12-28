/**
 * First-party, cookie-free analytics tracker.
 *
 * - No-ops during SSR/prerender, when Do Not Track is enabled, or when the user switched
 *   analytics off in Settings (`localStorage["starter:analyticsOptOut"] = "1"`).
 * - A random visitor id lives in localStorage (`starter:vid`); no cookies, no third-party script.
 * - Events go to our own `POST /api/analytics/events` with the session token when signed in so
 *   the backend can link events to the account (and delete them when the account is deleted).
 * - Never pass emails, passwords, item titles or agent messages as props.
 */

import { getToken } from './token'

export type AnalyticsProps = Record<string, string | number | boolean>

// Keep in sync with backend/app/services/analytics.py ALLOWED_EVENTS (an offline test asserts it).
export type AnalyticsEventName =
  | 'pageview'
  | 'auth_tab_switched'
  | 'oauth_clicked'
  | 'auth_completed'
  | 'onboarding_completed'
  | 'item_created'
  | 'item_completed'
  | 'item_deleted'
  | 'agent_message_sent'
  | 'export_downloaded'
  | 'account_deleted'
  | 'data_reset'

const VISITOR_KEY = 'starter:vid'
const OPT_OUT_KEY = 'starter:analyticsOptOut'
const EVENTS_URL = '/api/analytics/events'

let memoryVisitorId = ''
let sentInitialReferrer = false

export function analyticsAllowed(): boolean {
  if (typeof window === 'undefined' || typeof navigator === 'undefined') return false
  if (navigator.doNotTrack === '1' || (window as Window & { doNotTrack?: string }).doNotTrack === '1') return false
  try {
    if (window.localStorage.getItem(OPT_OUT_KEY) === '1') return false
  } catch {
    /* storage disabled — still respect DNT; analytics keeps working with an in-memory id */
  }
  return true
}

export function analyticsOptedOut(): boolean {
  if (typeof window === 'undefined') return false
  try {
    return window.localStorage.getItem(OPT_OUT_KEY) === '1'
  } catch {
    return false
  }
}

/** Turn usage analytics off/on for this browser. Turning it off forgets the visitor id. */
export function setAnalyticsOptOut(optOut: boolean): void {
  try {
    if (optOut) {
      window.localStorage.setItem(OPT_OUT_KEY, '1')
      window.localStorage.removeItem(VISITOR_KEY)
    } else {
      window.localStorage.removeItem(OPT_OUT_KEY)
    }
  } catch {
    /* ignore */
  }
  memoryVisitorId = ''
}

export function getVisitorId(): string {
  if (typeof window === 'undefined') return ''
  if (memoryVisitorId) return memoryVisitorId
  try {
    const stored = window.localStorage.getItem(VISITOR_KEY)
    if (stored && /^[A-Za-z0-9_-]{8,64}$/.test(stored)) {
      memoryVisitorId = stored
      return stored
    }
    const fresh = (globalThis.crypto?.randomUUID?.() ?? `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 12)}`).replace(/[^A-Za-z0-9_-]/g, '')
    window.localStorage.setItem(VISITOR_KEY, fresh)
    memoryVisitorId = fresh
    return fresh
  } catch {
    memoryVisitorId = `mem-${Math.random().toString(36).slice(2, 14)}`
    return memoryVisitorId
  }
}

/** Collapse user-specific ids in dynamic routes before tracking the path. */
export function normalizeAnalyticsPath(pathname: string): string {
  const path = (pathname || '/').split('?')[0].split('#')[0]
  return (path.startsWith('/') ? path : '/' + path).replace(/^\/items\/[^/]+/, '/items/:id').slice(0, 160)
}

function send(event: { name: AnalyticsEventName; path: string; referrer?: string; props: AnalyticsProps }): void {
  if (!analyticsAllowed()) return
  try {
    const token = getToken()
    const headers: Record<string, string> = { 'content-type': 'application/json' }
    if (token) headers.authorization = `Bearer ${token}`
    const payload = {
      events: [
        {
          name: event.name,
          path: normalizeAnalyticsPath(event.path),
          referrer: event.referrer ?? '',
          visitorId: getVisitorId(),
          props: event.props,
        },
      ],
    }
    void fetch(EVENTS_URL, { method: 'POST', headers, body: JSON.stringify(payload), keepalive: true }).catch(() => {
      /* analytics must never affect the app */
    })
  } catch {
    /* storage/fetch unavailable */
  }
}

/** Fire a product event. Props must be flat, non-sensitive scalars. */
export function track(name: AnalyticsEventName, props: AnalyticsProps = {}): void {
  if (typeof window === 'undefined') return
  send({ name, path: window.location.pathname, props })
}

/** Track a route view. The external referrer is attached only to the first pageview of a visit. */
export function trackPageview(pathname: string): void {
  if (typeof window === 'undefined') return
  const referrer = sentInitialReferrer ? '' : document.referrer || ''
  sentInitialReferrer = true
  send({ name: 'pageview', path: pathname, referrer, props: {} })
}

/** Test helper: reset module-level state between tests. */
export function __resetAnalyticsForTests(): void {
  memoryVisitorId = ''
  sentInitialReferrer = false
}
