import { createFileRoute, Link, redirect } from '@tanstack/react-router'
import * as React from 'react'
import { AccountSettings } from '~/components/AccountSettings'
import { EmailSettings } from '~/components/EmailSettings'
import { GoogleCalendarSettings } from '~/components/GoogleCalendarSettings' // scaffold:calendar
import { PushSettings } from '~/components/PushSettings' // scaffold:push
import { TimezoneSelect } from '~/components/TimezoneSelect'
import { TopBar } from '~/components/TopBar'
import { api } from '~/lib/api'
import { analyticsOptedOut, setAnalyticsOptOut, track } from '~/lib/analytics' // scaffold:analytics
import { formatAuthError } from '~/lib/auth'
import { invalidateQueries, queryOptions, useQuery } from '~/lib/query'
import { detectedTimezone } from '~/lib/timezone'

export const Route = createFileRoute('/settings')({
  beforeLoad: async () => {
    const me = await api.authMe()
    if (me.required && !me.authenticated) throw redirect({ to: '/login' })
  },
  loader: async ({ context }) => {
    await Promise.all([
      context.queryClient.ensureQueryData(queryOptions('auth-me', api.authMe)),
      context.queryClient.ensureQueryData(queryOptions('settings', api.settings)),
    ])
    return null
  },
  component: SettingsPage,
})

function SettingsPage() {
  const { data: settingsData, error: settingsError, reload: reloadSettings } = useQuery('settings', api.settings)
  const [form, setForm] = React.useState({ name: '', timezone: detectedTimezone() })
  const [msg, setMsg] = React.useState('')
  const [saved, setSaved] = React.useState(false)
  // scaffold:analytics:start
  const [analyticsOn, setAnalyticsOn] = React.useState(true)

  React.useEffect(() => {
    setAnalyticsOn(!analyticsOptedOut())
  }, [])
  // scaffold:analytics:end

  React.useEffect(() => {
    if (settingsData) setForm({ name: settingsData.name || '', timezone: settingsData.timezone || detectedTimezone() })
  }, [settingsData])

  const loaded = settingsData !== undefined
  const loadError = settingsError ? formatAuthError(settingsError) : ''
  const loadSettings = reloadSettings

  const save = async (e: React.FormEvent) => {
    e.preventDefault()
    try {
      const stored = await api.saveSettings(form)
      setForm({ name: stored.name || '', timezone: stored.timezone || form.timezone })
      setMsg('Saved.')
      setSaved(true)
      invalidateQueries('agent-insight')
    } catch (err) {
      setMsg(formatAuthError(err))
      setSaved(false)
    }
  }

  const exportBackup = async () => {
    try {
      const blob = await api.exportData()
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = 'starter-export.json'
      document.body.appendChild(a)
      a.click()
      a.remove()
      window.setTimeout(() => URL.revokeObjectURL(url), 1000)
      track('export_downloaded') // scaffold:analytics
      setMsg('Backup downloaded.')
      setSaved(true)
    } catch (e) {
      setMsg(formatAuthError(e))
      setSaved(false)
    }
  }

  const startFresh = async () => {
    const ok = window.confirm('Start fresh? This deletes your items, events, agent conversation and notes. Your settings and device preferences stay.')
    if (!ok) return
    try {
      await api.resetData(true)
      track('data_reset') // scaffold:analytics
      window.location.assign('/')
    } catch (e) {
      setMsg(formatAuthError(e))
      setSaved(false)
    }
  }

  return (
    <div className="app-page min-h-screen">
      <TopBar />
      <div className="relative mx-auto max-w-xl px-4 py-10">
        <div className="glow -top-16 right-0 h-64 w-64" style={{ background: 'rgba(217,70,239,0.25)' }} aria-hidden="true" />
        <div className="eyebrow">Preferences</div>
        <h1 className="mt-1 gradient-text text-3xl font-black tracking-tight">Settings</h1>
        <p className="mt-2 text-[13px] text-white/65">Profile, account, notifications, integrations and your data.</p>

        <form onSubmit={save} className="glass relative mt-7 space-y-5 rounded-2xl p-6" data-testid="profile-settings">
          {!loaded && !loadError && (
            <p role="status" className="text-[12px] text-white/55">
              Loading your settings…
            </p>
          )}
          {loadError && (
            <p role="alert" className="flex flex-wrap items-center gap-2 text-[12px] text-rose-300">
              Couldn't load your settings. {loadError}
              <button type="button" onClick={loadSettings} className="btn btn-ghost btn-sm">
                Retry
              </button>
            </p>
          )}
          <fieldset disabled={!loaded} className="m-0 min-w-0 space-y-5 border-0 p-0">
            <label className="block">
              <span className="text-[12px] font-bold text-white/70">Name</span>
              <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Optional" maxLength={80} className="input mt-1.5" />
            </label>
            <label className="block">
              <span className="text-[12px] font-bold text-white/70">Timezone</span>
              <TimezoneSelect value={form.timezone} onChange={(timezone) => setForm({ ...form, timezone })} className="input mt-1.5" />
            </label>

            <div className="flex flex-wrap items-center gap-3 border-t border-white/[0.06] pt-5">
              <button type="submit" className="btn btn-primary px-5 py-2.5 text-[13px]">
                Save settings
              </button>
              <button type="button" onClick={exportBackup} className="btn btn-ghost px-4 py-2.5 text-[13px]">
                Export backup
              </button>
              <button type="button" onClick={startFresh} className="btn btn-ghost px-4 py-2.5 text-[13px] text-rose-300 hover:text-rose-200">
                Start fresh
              </button>
              {msg && <span className={`text-xs ${saved ? 'text-emerald-300' : 'text-rose-300'}`}>{msg}</span>}
            </div>
          </fieldset>
        </form>

        <AccountSettings />

        <EmailSettings />

        {/* scaffold:push:start */}
        <PushSettings />
        {/* scaffold:push:end */}

        {/* scaffold:calendar:start */}
        <GoogleCalendarSettings />
        {/* scaffold:calendar:end */}

        {/* scaffold:analytics:start */}
        <div className="glass relative mt-5 rounded-2xl p-6" data-testid="analytics-settings">
          <h2 className="eyebrow">Privacy</h2>
          <label className="mt-3 flex cursor-pointer items-start gap-3">
            <input
              type="checkbox"
              checked={analyticsOn}
              onChange={(e) => {
                const on = e.target.checked
                setAnalyticsOn(on)
                setAnalyticsOptOut(!on)
                setMsg(on ? 'Usage analytics enabled.' : 'Usage analytics turned off — your visitor id was removed.')
                setSaved(true)
              }}
              className="mt-0.5 h-4 w-4 accent-indigo-500"
            />
            <span className="text-[12.5px] leading-relaxed text-white/65">
              <b className="font-bold text-white/85">Anonymous usage analytics.</b> First-party page and product events (no cookies, no third-party scripts, no
              item titles or agent messages) so Starter can be improved. Turn this off at any time; Do Not Track is also honoured.
            </span>
          </label>
        </div>
        {/* scaffold:analytics:end */}

        <p className="relative mt-5 text-center text-[11px] text-white/40">
          <Link to="/privacy" className="font-semibold text-white/55 no-underline hover:text-white">
            Privacy Policy
          </Link>
          <span className="mx-2" aria-hidden="true">·</span>
          <Link to="/terms" className="font-semibold text-white/55 no-underline hover:text-white">
            Terms of Service
          </Link>
        </p>
      </div>
    </div>
  )
}
