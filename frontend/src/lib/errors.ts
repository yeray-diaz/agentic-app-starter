/** Turn "422: Some detail" (api.ts error format) into a clean, human message. */
export function formatApiError(e: unknown): string {
  const raw = String(e ?? '').replace(/^Error:\s*/, '')
  const m = raw.match(/^\d{3}:\s*(.*)$/)
  return (m ? m[1] : raw) || 'Something went wrong'
}
