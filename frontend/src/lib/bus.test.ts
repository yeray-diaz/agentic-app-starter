import { describe, expect, it, vi } from 'vitest'
import { bus } from './bus'

describe('typed event bus', () => {
  it('delivers events to subscribers of the same event only', () => {
    const refresh = vi.fn()
    const prefs = vi.fn()
    const offRefresh = bus.on('refresh', refresh)
    const offPrefs = bus.on('nudge-prefs', prefs)
    bus.emit('refresh')
    expect(refresh).toHaveBeenCalledTimes(1)
    expect(prefs).not.toHaveBeenCalled()
    bus.emit('nudge-prefs')
    expect(prefs).toHaveBeenCalledTimes(1)
    offRefresh()
    offPrefs()
    bus.emit('refresh')
    expect(refresh).toHaveBeenCalledTimes(1) // unsubscribed
  })

  it('supports multiple subscribers and unsubscribing one does not affect the other', () => {
    const a = vi.fn()
    const b = vi.fn()
    const offA = bus.on('nudge-prefs', a)
    const offB = bus.on('nudge-prefs', b)
    bus.emit('nudge-prefs')
    offA()
    bus.emit('nudge-prefs')
    offB()
    expect(a).toHaveBeenCalledTimes(1)
    expect(b).toHaveBeenCalledTimes(2)
  })
})
