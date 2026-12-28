// @vitest-environment jsdom
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  __resetAnalyticsForTests,
  analyticsAllowed,
  analyticsOptedOut,
  normalizeAnalyticsPath,
  setAnalyticsOptOut,
  track,
  trackPageview,
} from './analytics'

describe('first-party analytics tracker', () => {
  const fetchMock = vi.fn()

  beforeEach(() => {
    window.localStorage.clear()
    __resetAnalyticsForTests()
    fetchMock.mockReset()
    fetchMock.mockResolvedValue(new Response('{}', { status: 200 }))
    vi.stubGlobal('fetch', fetchMock)
    Object.defineProperty(navigator, 'doNotTrack', { value: null, configurable: true })
  })

  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('normalises dynamic ids out of tracked paths', () => {
    expect(normalizeAnalyticsPath('/items/abc123?token=secret#frag')).toBe('/items/:id')
    expect(normalizeAnalyticsPath('/items')).toBe('/items')
    expect(normalizeAnalyticsPath('settings')).toBe('/settings')
  })

  it('sends product events with a visitor id and flat props', () => {
    track('item_created', { priority: 1 })
    expect(fetchMock).toHaveBeenCalledTimes(1)
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('/api/analytics/events')
    expect(init.method).toBe('POST')
    const body = JSON.parse(init.body)
    expect(body.events).toHaveLength(1)
    expect(body.events[0]).toMatchObject({ name: 'item_created', path: '/', props: { priority: 1 } })
    expect(body.events[0].visitorId).toMatch(/^[A-Za-z0-9_-]{8,64}$/)
  })

  it('attaches the external referrer only to the first pageview', () => {
    Object.defineProperty(document, 'referrer', { value: 'https://news.example.com/post', configurable: true })
    trackPageview('/')
    trackPageview('/settings')
    const first = JSON.parse(fetchMock.mock.calls[0][1].body).events[0]
    const second = JSON.parse(fetchMock.mock.calls[1][1].body).events[0]
    expect(first.referrer).toBe('https://news.example.com/post')
    expect(second.referrer).toBe('')
  })

  it('respects the analytics opt-out and forgets the visitor id', () => {
    expect(analyticsOptedOut()).toBe(false)
    track('pageview')
    expect(window.localStorage.getItem('starter:vid')).toBeTruthy()

    setAnalyticsOptOut(true)
    expect(analyticsOptedOut()).toBe(true)
    expect(window.localStorage.getItem('starter:vid')).toBeNull()
    expect(analyticsAllowed()).toBe(false)

    fetchMock.mockClear()
    track('item_completed')
    expect(fetchMock).not.toHaveBeenCalled()

    setAnalyticsOptOut(false)
    expect(analyticsOptedOut()).toBe(false)
    track('item_completed')
    expect(fetchMock).toHaveBeenCalledTimes(1)
  })

  it('honours Do Not Track', () => {
    Object.defineProperty(navigator, 'doNotTrack', { value: '1', configurable: true })
    expect(analyticsAllowed()).toBe(false)
    track('pageview')
    expect(fetchMock).not.toHaveBeenCalled()
  })

  it('never throws when the network fails', () => {
    fetchMock.mockRejectedValue(new Error('offline'))
    expect(() => track('pageview')).not.toThrow()
  })
})
