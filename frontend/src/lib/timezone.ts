/** IANA timezone helpers shared by login and settings. */

const FALLBACK_ZONES = [
  'UTC',
  'Europe/London',
  'Europe/Madrid',
  'Europe/Berlin',
  'Europe/Paris',
  'America/New_York',
  'America/Chicago',
  'America/Denver',
  'America/Los_Angeles',
  'America/Mexico_City',
  'America/Bogota',
  'America/Sao_Paulo',
  'Africa/Casablanca',
  'Asia/Dubai',
  'Asia/Kolkata',
  'Asia/Singapore',
  'Asia/Tokyo',
  'Australia/Sydney',
  'Pacific/Auckland',
]

export function detectedTimezone(): string {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone || 'UTC'
  } catch {
    return 'UTC'
  }
}

/** Full IANA list when the browser supports it, otherwise a useful short list. */
export function timezoneList(): string[] {
  try {
    const intl = Intl as typeof Intl & { supportedValuesOf?: (key: string) => string[] }
    if (typeof intl.supportedValuesOf === 'function') {
      const zones = intl.supportedValuesOf('timeZone')
      if (Array.isArray(zones) && zones.length > 20) return zones
    }
  } catch {
    /* older browser — fall through to the short list */
  }
  return FALLBACK_ZONES
}

/** Sorted options, always containing the currently selected zone. */
export function timezoneOptions(current: string, base: string[] = timezoneList()): string[] {
  const set = new Set(base)
  if (current) set.add(current)
  return Array.from(set).sort((a, b) => a.localeCompare(b))
}
