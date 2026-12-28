/**
 * Tiny query cache + `useQuery` hook.
 *
 * - dedupes concurrent fetches for the same key
 * - serves cached data while it is fresh (staleMs) instead of re-fetching on every mount
 * - `invalidateQueries()` marks entries stale; anything subscribed re-fetches
 * - the global `refresh` event on the bus invalidates everything (except agent insights unless
 *   `{ insight: true }` is passed, since those are cached per user/surface/state/time-bucket)
 */
import { useCallback, useEffect, useReducer, useRef } from 'react'
import { bus } from './bus'

type Entry = {
  data: unknown
  error: string
  loading: boolean
  updated: number
  promise: Promise<unknown> | null
  subscribers: Set<(refetch: boolean) => void>
}

const cache = new Map<string, Entry>()
const DEFAULT_STALE_MS = 30_000

function entryFor(key: string): Entry {
  let e = cache.get(key)
  if (!e) {
    e = { data: undefined, error: '', loading: false, updated: 0, promise: null, subscribers: new Set() }
    cache.set(key, e)
  }
  return e
}

/**
 * Tell subscribers an entry changed. `refetch=true` is only for explicit invalidation;
 * normal completion notifications just re-render (otherwise a failed fetch would loop forever).
 */
function notify(e: Entry, refetch = false) {
  e.subscribers.forEach((fn) => fn(refetch))
}

/** Fetch `key` through the cache. Returns cached data when fresh; dedupes in-flight requests. */
export function fetchQuery<T>(key: string, fetcher: () => Promise<T>, staleMs: number = DEFAULT_STALE_MS): Promise<T> {
  const e = entryFor(key)
  if (e.data !== undefined && Date.now() - e.updated < staleMs) return Promise.resolve(e.data as T)
  if (e.promise) return e.promise as Promise<T>
  e.loading = true
  e.error = ''
  const p = Promise.resolve()
    .then(fetcher)
    .then((data) => {
      e.data = data
      e.error = ''
      e.updated = Date.now()
      return data
    })
    .catch((err) => {
      e.error = String(err)
      throw err
    })
    .finally(() => {
      e.loading = false
      e.promise = null
      notify(e)
    })
  e.promise = p
  notify(e)
  return p
}

export function invalidateQueries(prefix = ''): void {
  for (const [key, e] of cache) {
    if (key.startsWith(prefix)) {
      e.updated = 0
      notify(e, true)
    }
  }
}

export function getQueryState<T>(key: string): { data: T | undefined; error: string; loading: boolean } {
  const e = cache.get(key)
  return { data: e?.data as T | undefined, error: e?.error ?? '', loading: !!e?.loading }
}

export function clearQueryCache(): void {
  cache.clear()
}

bus.on('refresh', (payload) => {
  const includeInsight = Boolean(payload && payload.insight) // scaffold:agent
  for (const [key, e] of cache) {
    if (!includeInsight && key.startsWith('agent-insight:')) continue // scaffold:agent
    e.updated = 0
    notify(e, true)
  }
})

export function useQuery<T>(key: string | null, fetcher: () => Promise<T>, opts: { staleMs?: number } = {}) {
  const staleMs = opts.staleMs ?? DEFAULT_STALE_MS
  const fetcherRef = useRef(fetcher)
  fetcherRef.current = fetcher
  const [, force] = useReducer((x: number) => x + 1, 0)

  useEffect(() => {
    if (!key) return
    const e = entryFor(key)
    const run = () => {
      fetchQuery(key, () => fetcherRef.current(), staleMs)
        .then(() => force())
        .catch(() => force())
    }
    const subscriber = (refetch: boolean) => {
      force()
      if (refetch) run()
    }
    e.subscribers.add(subscriber)
    run()
    return () => {
      e.subscribers.delete(subscriber)
    }
  }, [key, staleMs])

  const reload = useCallback(() => {
    if (!key) return
    invalidateQueries(key)
  }, [key])

  const state = key ? getQueryState<T>(key) : { data: undefined, error: '', loading: false }
  return { ...state, reload }
}
