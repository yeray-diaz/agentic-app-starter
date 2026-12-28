import { beforeEach, describe, expect, it, vi } from 'vitest'
import { bus } from './bus'
import { clearQueryCache, fetchQuery, getQueryState, invalidateQueries } from './query'

describe('query cache', () => {
  beforeEach(() => clearQueryCache())

  it('dedupes concurrent fetches for the same key', async () => {
    const fetcher = vi.fn().mockResolvedValue([1, 2, 3])
    const [a, b] = await Promise.all([fetchQuery('items', fetcher), fetchQuery('items', fetcher)])
    expect(fetcher).toHaveBeenCalledTimes(1)
    expect(a).toEqual([1, 2, 3])
    expect(b).toEqual([1, 2, 3])
  })

  it('serves fresh cache without calling the fetcher again', async () => {
    const fetcher = vi.fn().mockResolvedValue('v1')
    await fetchQuery('x', fetcher)
    expect(await fetchQuery('x', fetcher)).toBe('v1')
    expect(fetcher).toHaveBeenCalledTimes(1)
    expect(getQueryState<string>('x').data).toBe('v1')
  })

  it('refetches after invalidation and after staleness', async () => {
    const fetcher = vi.fn().mockResolvedValueOnce('v1').mockResolvedValueOnce('v2').mockResolvedValueOnce('v3')
    await fetchQuery('y', fetcher, 10_000)
    invalidateQueries('y')
    expect(await fetchQuery('y', fetcher, 10_000)).toBe('v2')
    expect(fetcher).toHaveBeenCalledTimes(2)
    // staleness
    await new Promise((r) => setTimeout(r, 15))
    expect(await fetchQuery('y', fetcher, 10)).toBe('v3')
    expect(fetcher).toHaveBeenCalledTimes(3)
  })

  it('the refresh event on the bus invalidates the whole cache', async () => {
    const fetcher = vi.fn().mockResolvedValueOnce('a').mockResolvedValueOnce('b')
    await fetchQuery('z', fetcher)
    bus.emit('refresh')
    expect(getQueryState<string>('z').data).toBe('a') // still served while refetching
    expect(await fetchQuery('z', fetcher)).toBe('b')
  })

  it('keeps the error message when a fetch fails and retries on next call', async () => {
    const fetcher = vi.fn().mockRejectedValueOnce(new Error('boom')).mockResolvedValueOnce('ok')
    await expect(fetchQuery('err', fetcher)).rejects.toThrow('boom')
    expect(getQueryState('err').error).toContain('boom')
    expect(await fetchQuery('err', fetcher)).toBe('ok')
    expect(getQueryState('err').error).toBe('')
  })
})

// scaffold:agent:start
describe('refresh event and agent insights', () => {
  it('does not invalidate agent insights on a normal refresh, only with insight: true', async () => {
    clearQueryCache()
    const insightFetcher = vi.fn().mockResolvedValueOnce('i1').mockResolvedValueOnce('i2')
    const itemsFetcher = vi.fn().mockResolvedValueOnce('g1').mockResolvedValueOnce('g2')
    await fetchQuery('agent-insight:dashboard::', insightFetcher)
    await fetchQuery('items', itemsFetcher)

    bus.emit('refresh')
    expect(await fetchQuery('agent-insight:dashboard::', insightFetcher)).toBe('i1')
    expect(insightFetcher).toHaveBeenCalledTimes(1) // insight stayed cached
    expect(await fetchQuery('items', itemsFetcher)).toBe('g2')
    expect(itemsFetcher).toHaveBeenCalledTimes(2)

    bus.emit('refresh', { insight: true })
    expect(await fetchQuery('agent-insight:dashboard::', insightFetcher)).toBe('i2')
    expect(insightFetcher).toHaveBeenCalledTimes(2)
  })
})
// scaffold:agent:end
