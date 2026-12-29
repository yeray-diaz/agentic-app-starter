/**
 * TanStack Query integration layer.
 *
 * All server state is cached by @tanstack/react-query. This module keeps the small
 * string-keyed API used across the components while route loaders prefetch the same keys:
 *
 *   context.queryClient.ensureQueryData(queryOptions('items', api.items))
 *   const { data } = useQuery('items', api.items)   // hydrated from SSR, no duplicate fetch
 *
 * `invalidateQueries(prefix)` invalidates every key whose first element starts with the
 * prefix (keys are `[stringKey]`). The global `refresh` bus event invalidates everything,
 * except cached agent insights unless `{ insight: true }` is passed.
 */
import { QueryClient, useQuery as useReactQuery } from '@tanstack/react-query'
import { useCallback } from 'react'
import { bus } from './bus'

const DEFAULT_STALE_MS = 30_000
let activeClient: QueryClient | null = null

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: DEFAULT_STALE_MS,
        retry: false,
        refetchOnWindowFocus: false,
        refetchOnReconnect: false,
      },
      mutations: { retry: false },
    },
  })
}

/** Register the client-side QueryClient so non-React helpers can invalidate/read it. */
export function setActiveQueryClient(client: QueryClient): void {
  activeClient = client
}

function client(): QueryClient {
  if (!activeClient) activeClient = createQueryClient()
  return activeClient
}

export function queryKey(key: string): [string] {
  return [key]
}

export function queryOptions<T>(key: string, fetcher: () => Promise<T>, staleMs: number = DEFAULT_STALE_MS) {
  return { queryKey: queryKey(key), queryFn: fetcher, staleTime: staleMs } as const
}

function errorText(error: unknown): string {
  if (!error) return ''
  if (error instanceof Error) return error.message
  return String(error)
}

export async function fetchQuery<T>(key: string, fetcher: () => Promise<T>, staleMs: number = DEFAULT_STALE_MS): Promise<T> {
  return client().fetchQuery<T>(queryOptions(key, fetcher, staleMs))
}

export function invalidateQueries(prefix = ''): void {
  void client().invalidateQueries({
    predicate: (query) => String(query.queryKey[0] ?? '').startsWith(prefix),
  })
}

export function getQueryState<T>(key: string): { data: T | undefined; error: string; loading: boolean } {
  const state = client().getQueryState<T>(queryKey(key))
  return {
    data: state?.data,
    error: errorText(state?.error),
    loading: Boolean(state && state.fetchStatus === 'fetching' && state.data === undefined),
  }
}

export function clearQueryCache(): void {
  client().clear()
}

bus.on('refresh', (payload) => {
  const includeInsight = Boolean(payload && payload.insight) // scaffold:agent
  void client().invalidateQueries({
    predicate: (query) => {
      const key = String(query.queryKey[0] ?? '')
      if (!includeInsight && key.startsWith('agent-insight:')) return false // scaffold:agent
      return true
    },
  })
})

export function useQuery<T>(key: string | null, fetcher: () => Promise<T>, opts: { staleMs?: number } = {}) {
  const query = useReactQuery<T>({
    queryKey: queryKey(key ?? '__disabled__'),
    queryFn: fetcher,
    enabled: key !== null,
    staleTime: opts.staleMs ?? DEFAULT_STALE_MS,
    retry: false,
  })
  const reload = useCallback(() => {
    if (key) void client().invalidateQueries({ queryKey: queryKey(key) })
  }, [key])
  return {
    data: key ? query.data : undefined,
    error: query.error ? errorText(query.error) : '',
    loading: key ? query.isLoading || (query.isFetching && query.data === undefined) : false,
    reload,
  }
}
