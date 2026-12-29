/**
 * Legacy localStorage session token helpers.
 *
 * Session auth now lives in an HttpOnly cookie set by the backend. These helpers only clear
 * any old token left in localStorage by previous versions and are kept for compatibility.
 */
export const TOKEN_KEY = 'starter:token'

export function getToken(): string | null {
  return null
}

export function setToken(_token: string): void {
  /* no-op: sessions are HttpOnly cookies now */
}

export function clearToken(): void {
  try {
    if (typeof window !== 'undefined') window.localStorage.removeItem(TOKEN_KEY)
  } catch {
    /* storage disabled */
  }
}
