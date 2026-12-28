import * as React from 'react'
import { api, type CalendarStatus } from '~/lib/api'
import { formatApiError } from '~/lib/errors'
import { useQuery } from '~/lib/query'

function eventDateLabel(d: string) {
  try {
    return new Date(d + 'T00:00:00').toLocaleDateString('en', { weekday: 'short', day: 'numeric', month: 'short' })
  } catch {
    return d
  }
}

function eventTime(e: { allDay: boolean; start: string; end: string }) {
  if (e.allDay) return 'All day'
  if (e.start && e.end) return `${e.start}–${e.end}`
  return e.start || e.end || ''
}

function SyncErrorText({ text }: { text: string }) {
  const parts = text.split(/(https?:\/\/\S+)/g)
  return (
    <>
      {parts.map((part, i) =>
        /^https?:\/\//.test(part) ? (
          <a key={i} href={part} target="_blank" rel="noreferrer" className="font-semibold text-indigo-200 underline hover:text-white">
            {part}
          </a>
        ) : (
          <React.Fragment key={i}>{part}</React.Fragment>
        ),
      )}
    </>
  )
}

const ERROR_COPY: Record<string, string> = {
  cancelled: 'Google Calendar connection was cancelled.',
  unavailable: 'Google Calendar isn’t configured on this server.',
  calendar_failed: 'We couldn’t connect Google Calendar — please try again.',
  invalid_state: 'That calendar connection link expired — try connecting again.',
  failed: 'Google Calendar connection failed — please try again.',
}

/**
 * Settings → Google Calendar (read-only). Generic third-party connection UI: connect via OAuth,
 * view the cached upcoming events, sync on demand, disconnect (deletes the stored tokens).
 */
export function GoogleCalendarSettings() {
  const { data, error, reload } = useQuery<CalendarStatus>('calendar-status', api.calendarStatus, { staleMs: 5000 })
  const [busy, setBusy] = React.useState<'connect' | 'sync' | 'disconnect' | null>(null)
  const [notice, setNotice] = React.useState<{ ok: boolean; text: string } | null>(null)

  React.useEffect(() => {
    try {
      const params = new URLSearchParams(window.location.search)
      const connected = params.get('calendar')
      const err = params.get('calendar_error')
      if (!connected && !err) return
      if (connected) setNotice({ ok: true, text: 'Google Calendar connected ✓ The agent can now see your upcoming events.' })
      if (err) setNotice({ ok: false, text: ERROR_COPY[err] || 'Google Calendar connection failed — please try again.' })
      params.delete('calendar')
      params.delete('calendar_error')
      const qs = params.toString()
      window.history.replaceState({}, '', window.location.pathname + (qs ? `?${qs}` : '') + window.location.hash)
      reload()
    } catch {
      /* ignore */
    }
  }, [reload])

  const connect = async () => {
    setBusy('connect')
    setNotice(null)
    try {
      const { url } = await api.calendarConnectUrl()
      window.location.assign(url)
    } catch (e) {
      setNotice({ ok: false, text: formatApiError(e) })
      setBusy(null)
    }
  }

  const sync = async () => {
    setBusy('sync')
    setNotice(null)
    try {
      await api.calendarSync()
      reload()
      setNotice({ ok: true, text: 'Calendar synced ✓' })
    } catch (e) {
      setNotice({ ok: false, text: formatApiError(e) })
      reload()
    } finally {
      setBusy(null)
    }
  }

  const disconnect = async () => {
    if (!window.confirm('Disconnect Google Calendar? Starter will stop reading your events and delete its stored copy and tokens.')) return
    setBusy('disconnect')
    setNotice(null)
    try {
      await api.calendarDisconnect()
      reload()
      setNotice({ ok: true, text: 'Google Calendar disconnected.' })
    } catch (e) {
      setNotice({ ok: false, text: formatApiError(e) })
    } finally {
      setBusy(null)
    }
  }

  const configured = data?.configured ?? false
  const connected = data?.connected ?? false
  const events = data?.events ?? []
  const synced = data?.lastSyncedAt ? new Date(data.lastSyncedAt).toLocaleString() : ''

  return (
    <div className="glass relative mt-5 space-y-4 rounded-2xl p-6" data-testid="calendar-settings">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="eyebrow">Google Calendar</h2>
          <p className="mt-1.5 max-w-xl text-[12.5px] leading-relaxed text-white/55">
            Read-only. Let the agent see your upcoming events so its answers fit around real meetings and commitments. Starter never creates, edits or deletes
            calendar events, and tokens are stored encrypted at rest.
          </p>
        </div>
        <span className="pill shrink-0">{connected ? 'connected' : 'not connected'}</span>
      </div>

      {error && (
        <p role="alert" className="text-[11.5px] text-rose-300">
          Couldn't load calendar status. {formatApiError(error)}
        </p>
      )}

      {data && !configured ? (
        <p className="text-[11.5px] leading-relaxed text-amber-200/90">
          Google Calendar isn’t configured on this server yet (Google OAuth client credentials are missing).
        </p>
      ) : connected ? (
        <div className="space-y-3">
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={sync} disabled={busy !== null} className="btn btn-ghost btn-sm">
              {busy === 'sync' ? 'Syncing…' : 'Sync now'}
            </button>
            <button type="button" onClick={disconnect} disabled={busy !== null} className="btn btn-ghost btn-sm text-rose-300 hover:text-rose-200">
              {busy === 'disconnect' ? 'Disconnecting…' : 'Disconnect'}
            </button>
            <span className="ml-auto text-[11px] text-white/45">{synced ? `Last synced ${synced}` : 'Not synced yet'}</span>
          </div>
          {data?.syncError && (
            <p role="alert" className="break-words text-[11.5px] leading-relaxed text-amber-200/90">
              Last sync had a problem: <SyncErrorText text={data.syncError} />
            </p>
          )}
          <div className="glass-soft rounded-xl p-3">
            <div className="eyebrow">Next few days</div>
            {events.length === 0 ? (
              <p className="mt-2 text-[12px] text-white/45">No upcoming events in the next few days.</p>
            ) : (
              <ul className="mt-2 space-y-1.5">
                {events.slice(0, 10).map((e) => (
                  <li key={e.id || `${e.date}-${e.start}-${e.title}`} className="flex items-baseline gap-3 text-[12px]">
                    <span className="tabular w-[5.5rem] shrink-0 text-[11px] font-bold text-white/50">{eventDateLabel(e.date)}</span>
                    <span className="tabular w-[5.5rem] shrink-0 text-[11px] text-white/55">{eventTime(e)}</span>
                    <span className="min-w-0 flex-1 truncate text-white/80" title={e.title}>
                      {e.title}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-3">
          <button type="button" onClick={connect} disabled={busy !== null || !configured} className="btn btn-primary btn-sm">
            {busy === 'connect' ? 'Opening Google…' : 'Connect Google Calendar'}
          </button>
          <span className="text-[11px] text-white/45">You’ll choose your Google account and allow read-only calendar access. Disconnect anytime.</span>
        </div>
      )}

      {notice && (
        <p role="status" className={`text-[11.5px] leading-relaxed ${notice.ok ? 'text-emerald-300' : 'text-amber-200/90'}`}>
          {notice.text}
        </p>
      )}
    </div>
  )
}
