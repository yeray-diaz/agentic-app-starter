import * as React from 'react'
import { api, type EmailPrefs } from '~/lib/api'
import { formatApiError } from '~/lib/errors'
import { invalidateQueries, useQuery } from '~/lib/query'

/**
 * Settings → Email: daily digest preferences (enabled, delivery hour, optional recipient override)
 * and a test-send button. Uses the shared `/api/email/*` contract from the starter.
 */
export function EmailSettings() {
  const { data, error, reload } = useQuery<EmailPrefs>('email-prefs', api.emailPrefs)
  const [enabled, setEnabled] = React.useState(true)
  const [hour, setHour] = React.useState(7)
  const [to, setTo] = React.useState('')
  const [busy, setBusy] = React.useState(false)
  const [testBusy, setTestBusy] = React.useState(false)
  const [notice, setNotice] = React.useState('')
  const [actionError, setActionError] = React.useState('')

  React.useEffect(() => {
    if (!data) return
    setEnabled(data.enabled)
    setHour(data.hour)
    setTo(data.to || '')
  }, [data])

  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setNotice('')
    setActionError('')
    try {
      const saved = await api.saveEmailPrefs({ enabled, hour, to: to.trim() })
      setEnabled(saved.enabled)
      setHour(saved.hour)
      setTo(saved.to || '')
      setNotice(saved.enabled ? `Daily digest enabled at ${String(saved.hour).padStart(2, '0')}:00 → ${saved.to || 'your account email'}.` : 'Daily digest disabled.')
      invalidateQueries('email-prefs')
    } catch (err) {
      setActionError(formatApiError(err))
    } finally {
      setBusy(false)
    }
  }

  const sendTest = async () => {
    setTestBusy(true)
    setNotice('')
    setActionError('')
    try {
      const res = await api.emailTest()
      if (res.ok) setNotice(`Test email sent to ${res.to} (${res.provider}).`)
      else setActionError(`Test email failed: ${res.error || 'unknown error'}`)
    } catch (err) {
      setActionError(formatApiError(err))
    } finally {
      setTestBusy(false)
    }
  }

  return (
    <div className="glass relative mt-5 rounded-2xl p-6" data-testid="email-settings">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <h2 className="eyebrow">Daily email digest</h2>
          <p className="mt-1.5 max-w-2xl text-[12px] leading-relaxed text-white/55">
            One concise summary email per day at your chosen local time. You can disable it at any time.
          </p>
        </div>
        <span className="pill shrink-0">{data ? (data.configured ? (data.provider === 'console' ? 'console (log only)' : data.provider === 'resend' ? 'Resend API' : `SMTP · ${data.provider}`) : 'not configured') : 'loading'}</span>
      </div>

      {error ? (
        <p role="alert" className="mt-3 flex flex-wrap items-center gap-2 text-[12px] text-rose-300">
          Couldn’t load email preferences. {formatApiError(error)}
          <button type="button" onClick={reload} className="btn btn-ghost btn-sm">
            Retry
          </button>
        </p>
      ) : !data ? (
        <p className="mt-3 text-[12px] text-white/45">Loading email preferences…</p>
      ) : (
        <form onSubmit={save} className="mt-4 space-y-3">
          <label className="flex cursor-pointer items-start gap-3">
            <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} className="mt-0.5 h-4 w-4 accent-indigo-500" />
            <span className="text-[12.5px] leading-relaxed text-white/65">
              <b className="font-bold text-white/85">Send my daily digest</b> by email
            </span>
          </label>
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="block">
              <span className="text-[12px] font-bold text-white/70">Delivery hour (local time)</span>
              <select value={hour} onChange={(e) => setHour(Number(e.target.value))} className="input mt-1.5" aria-label="Digest delivery hour">
                {Array.from({ length: 24 }, (_, h) => (
                  <option key={h} value={h}>
                    {String(h).padStart(2, '0')}:00
                  </option>
                ))}
              </select>
            </label>
            <label className="block">
              <span className="text-[12px] font-bold text-white/70">Send to</span>
              <input type="email" value={to} onChange={(e) => setTo(e.target.value)} placeholder="Your account email" maxLength={200} className="input mt-1.5" />
            </label>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button type="submit" disabled={busy} className="btn btn-primary px-4 py-2 text-[12.5px]">
              {busy ? 'Saving…' : 'Save email preferences'}
            </button>
            <button type="button" disabled={testBusy} onClick={() => void sendTest()} className="btn btn-ghost px-3 py-2 text-[12.5px]">
              {testBusy ? 'Sending…' : 'Send test email'}
            </button>
            {notice && <span className="text-[11.5px] text-emerald-300">{notice}</span>}
            {actionError && (
              <span role="alert" className="text-[11.5px] text-rose-300">
                {actionError}
              </span>
            )}
          </div>
          {!data.configured && (
            <p className="text-[11.5px] leading-relaxed text-white/45">
              SMTP is not configured on the server yet — set the <code className="rounded bg-white/10 px-1">STARTER_SMTP_HOST</code>,{' '}
              <code className="rounded bg-white/10 px-1">STARTER_EMAIL_FROM</code> and credentials to deliver real email.
            </p>
          )}
        </form>
      )}
    </div>
  )
}
