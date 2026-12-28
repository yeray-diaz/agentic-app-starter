/**
 * Tiny typed in-app event bus.
 * Replaces ad-hoc `window` CustomEvents so events are typed, discoverable and easy to remove.
 */

type Events = {
  /** Data changed somewhere — pages re-fetch. `{ insight: true }` also invalidates agent insights. */
  refresh: { insight?: boolean } | undefined
  /** Notification preferences changed. */
  'nudge-prefs': undefined
}

type Handler = (payload: unknown) => void

const listeners = new Map<keyof Events, Set<Handler>>()

export const bus = {
  on<K extends keyof Events>(event: K, fn: (payload: Events[K]) => void): () => void {
    let set = listeners.get(event)
    if (!set) {
      set = new Set()
      listeners.set(event, set)
    }
    set.add(fn as Handler)
    return () => {
      set!.delete(fn as Handler)
    }
  },
  emit<K extends keyof Events>(event: K, payload?: Events[K]): void {
    listeners.get(event)?.forEach((fn) => fn(payload))
  },
}
