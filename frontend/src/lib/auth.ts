import { api } from './api'
import { bus } from './bus'
import { formatApiError } from './errors'
import { clearQueryCache } from './query'
import { clearToken } from './token'

/** Shared auth-form error formatter. */
export const formatAuthError = formatApiError

export async function signOut(_required = false): Promise<void> {
  try {
    await api.authLogout()
  } catch {
    /* token may already be invalid */
  }
  clearToken()
  clearQueryCache()
  bus.emit('refresh')
  // `/` shows the public landing when auth is required, or the local workspace otherwise.
  if (typeof window !== 'undefined') window.location.assign('/')
}
