import * as React from 'react'
import { api, type PushPrefs } from '~/lib/api'
import { bus } from '~/lib/bus'
import { notificationSupport, requestNotificationPermission, sendSystemNotification, serviceWorkerStatus, type NotificationPermissionState } from '~/lib/notifications'
import { enablePushPermission, pushSupport, subscribeForPush, unsubscribeFromPush } from '~/lib/push'
import { useQuery } from '~/lib/query'

const NOTIFY_PREFS_KEY = 'starter:notifyPrefs'

function readNotifyPrefs(): { system: boolean } {
  try {
    const raw = localStorage.getItem(NOTIFY_PREFS_KEY)
    if (raw) return { system: false, ...JSON.parse(raw) }
  } catch {
    /* ignore */
  }
  return { system: false }
}

function writeNotifyPrefs(p: { system: boolean }) {
  try {
    localStorage.setItem(NOTIFY_PREFS_KEY, JSON.stringify(p))
  } catch {
    /* ignore */
  }
  bus.emit('nudge-prefs')
}

/**
 * Settings → Notifications & reminders.
 * - while-open browser notifications (Notification API + service worker)
 * - daily Web Push reminder (VAPID; delivered even when the app is closed)
 * - PWA install hint
 * - agent runtime status
 */
export function PushSettings() {
  const [prefs, setPrefs] = React.useState<{ system: boolean }>({ system: false })
  const [perm, setPerm] = React.useState<NotificationPermissionState>('default')
  const [sw, setSw] = React.useState<'active' | 'none' | 'checking'>('checking')
  const [busy, setBusy] = React.useState(false)
  const [msg, setMsg] = React.useState('')
  const [preview, setPreview] = React.useState<{ title: string; body: string } | null>(null)
  const [installEvent, setInstallEvent] = React.useState<{ prompt: () => Promise<void>; userChoice: Promise<unknown> } | null>(null)

  const [push, setPush] = React.useState<PushPrefs | null>(null)
  const [reminderTime, setReminderTime] = React.useState('09:00')
  const [pushBusy, setPushBusy] = React.useState(false)
  const [pushMsg, setPushMsg] = React.useState('')

  const { data: agent } = useQuery('agent-status', api.agentStatus) // scaffold:agent

  React.useEffect(() => {
    setPrefs(readNotifyPrefs())
    setPerm(notificationSupport().permission)
    serviceWorkerStatus().then(setSw)
    const onPrompt = (e: Event) => {
      e.preventDefault()
      setInstallEvent(e as unknown as { prompt: () => Promise<void>; userChoice: Promise<unknown> })
    }
    window.addEventListener('beforeinstallprompt', onPrompt)
    return () => window.removeEventListener('beforeinstallprompt', onPrompt)
  }, [])

  React.useEffect(() => {
    let cancelled = false
    api
      .pushPrefs()
      .then((p) => {
        if (cancelled) return
        setPush(p)
        setReminderTime(p.time)
      })
      .catch(() => {})
    return () => {
      cancelled = true
    }
  }, [])

  const update = (patch: Partial<{ system: boolean }>) => {
    const next = { ...readNotifyPrefs(), ...patch }
    setPrefs(next)
    writeNotifyPrefs(next)
  }

  const refreshPush = async () => {
    try {
      const p = await api.pushPrefs()
      setPush(p)
      setReminderTime(p.time)
      return p
    } catch {
      return null
    }
  }

  const enableReminder = async () => {
    if (!push) return
    if (!push.configured || !push.publicKey) {
      setPushMsg('Server push reminders are not configured on this server (missing VAPID keys).')
      return
    }
    const support = pushSupport()
    if (!support.supported) {
      setPushMsg(support.reason || 'Web Push is not supported in this browser.')
      return
    }
    setPushBusy(true)
    setPushMsg('')
    try {
      const permission = await enablePushPermission()
      setPerm(permission)
      if (permission !== 'granted') {
        setPushMsg('Notifications are not allowed yet — allow them for this site, then press “Enable reminder” again.')
        return
      }
      const sub = await subscribeForPush(push.publicKey)
      await api.savePushSubscription(sub)
      const next = await api.savePushPrefs({ enabled: true, time: reminderTime })
      setPush(next)
      setReminderTime(next.time)
      setPushMsg('Daily reminder enabled ✓ It will notify this browser once a day if you still have open items due today or overdue.')
    } catch (e) {
      setPushMsg(e instanceof Error ? e.message : String(e))
    } finally {
      setPushBusy(false)
    }
  }

  const disableReminder = async () => {
    if (!push) return
    setPushBusy(true)
    setPushMsg('')
    try {
      const next = await api.savePushPrefs({ enabled: false, time: reminderTime })
      setPush(next)
      setReminderTime(next.time)
      const endpoint = await unsubscribeFromPush()
      if (endpoint) await api.deletePushSubscription(endpoint).catch(() => null)
      await refreshPush()
      setPushMsg('Daily reminder turned off.')
    } catch (e) {
      setPushMsg(e instanceof Error ? e.message : String(e))
    } finally {
      setPushBusy(false)
    }
  }

  const saveReminderTime = async () => {
    if (!push) return
    setPushBusy(true)
    setPushMsg('')
    try {
      const next = await api.savePushPrefs({ enabled: push.enabled, time: reminderTime })
      setPush(next)
      setReminderTime(next.time)
      setPushMsg('Reminder time saved ✓')
    } catch (e) {
      setPushMsg(e instanceof Error ? e.message : String(e))
    } finally {
      setPushBusy(false)
    }
  }

  const testPush = async () => {
    setPushBusy(true)
    setPushMsg('')
    try {
      const res = await api.testPush()
      await refreshPush()
      if (res.sent > 0) {
        setPushMsg('Test reminder sent ✓ — if no banner appears, check your OS notification settings for this browser.')
      } else {
        setPushMsg('Test reminder could not be delivered. Turn the reminder off and on again to re-subscribe this browser.')
      }
    } catch (e) {
      setPushMsg(e instanceof Error ? e.message : String(e))
    } finally {
      setPushBusy(false)
    }
  }

  const enableSystem = async () => {
    setBusy(true)
    setMsg('')
    const result = await requestNotificationPermission()
    setPerm(result)
    setBusy(false)
    if (result === 'granted') {
      update({ system: true })
      setMsg('System notifications enabled ✓')
    } else if (result === 'unsupported') {
      setMsg("This browser doesn't support system notifications — in-app messages still work.")
    } else if (result === 'denied') {
      setMsg('Notifications are blocked by this browser. Open the site controls (padlock icon next to the URL) → Notifications → Allow, then try again.')
    } else {
      setMsg('No decision yet — press “Enable system notifications” again and choose Allow.')
    }
  }

  const testSystem = async () => {
    setBusy(true)
    setMsg('')
    const sample = { title: 'Starter notifications are working', body: 'This is a test notification from the starter.' }
    setPreview(sample) // always visible feedback, even if the OS suppresses notifications
    let permission = notificationSupport().permission
    if (permission === 'default') {
      permission = await requestNotificationPermission()
      setPerm(permission)
    }
    const res = await sendSystemNotification({ ...sample, url: '/', tag: 'starter-test' })
    setBusy(false)
    if (res.ok) {
      update({ system: true })
      const via = res.via === 'service-worker' ? 'the service worker' : 'the window API'
      setMsg(`System notification sent via ${via} ✓ — if you still don't see a banner, check your OS notification settings for this browser.`)
    } else if (res.reason === 'unsupported') {
      setMsg('This browser has no system notification API — here is the in-app preview instead.')
    } else if (res.reason === 'not-granted') {
      setMsg('The browser has not allowed notifications yet. Allow them for this site, then press “Send test notification” again.')
    } else {
      setMsg('Could not show a system notification: ' + res.reason)
    }
  }

  const install = async () => {
    if (!installEvent) return
    await installEvent.prompt()
    await installEvent.userChoice.catch(() => null)
    setInstallEvent(null)
  }

  const permLabel = perm === 'granted' ? 'allowed' : perm === 'denied' ? 'blocked' : perm === 'unsupported' ? 'not supported' : 'not asked yet'

  return (
    <div className="glass relative mt-5 space-y-5 rounded-2xl p-6" data-testid="push-settings">
      <div className="flex items-start justify-between gap-4">
        <div>
          <h2 className="eyebrow">Notifications &amp; reminders</h2>
          <p className="mt-1.5 text-[12.5px] text-white/55">
            Opt-in notifications for this browser. Nothing is sent unless you enable it, and you can turn it off at any time.
          </p>
        </div>
        <span className="pill shrink-0">{push?.enabled ? 'reminder on' : 'reminder off'}</span>
      </div>

      {/* ---------- while-open system notifications ---------- */}
      <div className="glass-soft rounded-xl p-4">
        <div className="eyebrow">While the app is open</div>
        <p className="mt-1.5 max-w-xl text-[12px] leading-relaxed text-white/60">
          Browser notifications for reminders and updates while Starter is open in a tab.
        </p>
        <div className="mt-3 flex flex-wrap items-center gap-3">
          {perm === 'granted' ? (
            <button type="button" onClick={() => update({ system: !prefs.system })} className={`btn btn-sm ${prefs.system ? 'btn-primary' : 'btn-ghost'}`}>
              {prefs.system ? '✓ System notifications' : 'System notifications off'}
            </button>
          ) : (
            <button type="button" onClick={enableSystem} disabled={busy} className="btn btn-ghost btn-sm">
              {busy ? 'Asking…' : perm === 'denied' ? 'Retry enabling notifications' : 'Enable system notifications'}
            </button>
          )}
          <button type="button" onClick={testSystem} disabled={busy} className="btn btn-ghost btn-sm">
            {busy ? 'Sending…' : 'Send test notification'}
          </button>
          <span className="ml-auto text-[10.5px] font-semibold uppercase tracking-[0.12em] text-white/40">
            Permission: {permLabel} · Service worker: {sw === 'checking' ? '…' : sw}
          </span>
        </div>
        {perm === 'denied' && (
          <p className="mt-2 text-[11.5px] leading-relaxed text-amber-200/90">
            This browser is blocking notifications for the site. Open the site controls (padlock / tune icon next to the URL) → Notifications → Allow, then reload.
          </p>
        )}
        {msg && (
          <p role="status" className={`mt-2 text-[11.5px] leading-relaxed ${msg.includes('✓') ? 'text-emerald-300' : 'text-amber-200/90'}`}>
            {msg}
          </p>
        )}
        {preview && (
          <div className="glass-soft mt-3 flex items-start gap-3 rounded-xl p-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-fuchsia-500 text-[15px] text-white">✦</span>
            <div className="min-w-0">
              <div className="text-[12.5px] font-extrabold text-white">{preview.title}</div>
              <div className="text-[12px] text-white/70">{preview.body}</div>
              <div className="mt-1 text-[9.5px] font-bold uppercase tracking-[0.14em] text-white/40">In-app preview of the notification</div>
            </div>
          </div>
        )}
      </div>

      {/* ---------- daily Web Push reminder ---------- */}
      <div className="glass-soft rounded-xl p-4" data-testid="push-reminder-settings">
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div>
            <div className="eyebrow">Daily push reminder</div>
            <p className="mt-1.5 max-w-xl text-[12px] leading-relaxed text-white/60">
              Optional browser notification once a day if you still have open items due today or overdue. Delivered by Starter even when the app is closed (HTTPS
              + a supported browser; on iPhone/iPad add Starter to your Home Screen first).
            </p>
          </div>
          <span className="pill shrink-0">{push?.enabled ? 'reminder on' : 'reminder off'}</span>
        </div>
        {push && !push.configured ? (
          <p className="mt-3 text-[11.5px] leading-relaxed text-amber-200/90">
            Server push reminders are not configured on this server yet (missing VAPID keys). Set <code className="rounded bg-white/10 px-1">STARTER_VAPID_PUBLIC_KEY</code>{' '}
            and <code className="rounded bg-white/10 px-1">STARTER_VAPID_PRIVATE_KEY</code> to enable them.
          </p>
        ) : (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {push?.enabled ? (
              <button type="button" onClick={disableReminder} disabled={pushBusy} className="btn btn-ghost btn-sm">
                {pushBusy ? 'Saving…' : 'Turn reminder off'}
              </button>
            ) : (
              <button type="button" onClick={enableReminder} disabled={pushBusy || !push?.configured} className="btn btn-primary btn-sm">
                {pushBusy ? 'Enabling…' : 'Enable reminder'}
              </button>
            )}
            <label className="flex items-center gap-2 text-[12px] text-white/65">
              at
              <input
                type="time"
                aria-label="Reminder time"
                value={reminderTime}
                onChange={(e) => setReminderTime(e.target.value)}
                disabled={pushBusy || !push?.configured}
                className="input w-[112px] px-2 py-1 text-[12px]"
              />
            </label>
            <button
              type="button"
              onClick={saveReminderTime}
              disabled={pushBusy || !push?.configured || reminderTime === push?.time}
              className="btn btn-ghost btn-sm"
            >
              Save time
            </button>
            <button type="button" onClick={testPush} disabled={pushBusy || !push?.configured || !push?.subscriptions} className="btn btn-ghost btn-sm">
              Send test reminder
            </button>
            <span className="ml-auto text-[11px] text-white/45">
              {push ? `${push.timezone} · ${push.subscriptions} browser${push.subscriptions === 1 ? '' : 's'} subscribed` : 'Loading…'}
            </span>
          </div>
        )}
        {push?.enabled && push.subscriptions === 0 && (
          <p className="mt-2 text-[11.5px] leading-relaxed text-amber-200/90">
            Reminder is on but no browser is subscribed yet. Turn it off, then enable it again in this browser to subscribe.
          </p>
        )}
        {pushMsg && (
          <p role="status" className={`mt-2 text-[11.5px] leading-relaxed ${pushMsg.includes('✓') ? 'text-emerald-300' : 'text-amber-200/90'}`}>
            {pushMsg}
          </p>
        )}
      </div>

      <div className="grid gap-3 border-t border-white/[0.06] pt-5 sm:grid-cols-2">
        {/* scaffold:agent:start */}
        <div className="glass-soft rounded-xl p-3">
          <div className="eyebrow">Agent</div>
          <p className="mt-2 text-[12px] text-white/65">
            {agent ? (
              agent.mode === 'llm' ? (
                <>
                  Running as <b className="text-white">LLM · {agent.model}</b> — LangGraph agent on Atlas Agent Engine with durable sessions and per-user memory.
                  Your messages, workspace snapshot and long-term memories are sent to Agent Engine and its model provider.
                </>
              ) : (
                <>
                  <b className="text-white">LLM not configured</b> — Agent Engine is not configured on this server; the agent is unavailable.
                </>
              )
            ) : (
              'Checking…'
            )}
          </p>
          {agent?.mode !== 'llm' && (
            <p className="mt-1 text-[11px] leading-snug text-white/45">
              The server operator must deploy the Atlas Agent Engine workspace and set <code className="rounded bg-white/10 px-1">STARTER_AGENT_ENGINE_*</code> plus the
              workspace LLM secrets.
            </p>
          )}
        </div>
        {/* scaffold:agent:end */}
        <div className="glass-soft rounded-xl p-3">
          <div className="eyebrow">Install as an app</div>
          {installEvent ? (
            <button type="button" onClick={install} className="btn btn-ghost btn-sm mt-2">
              Install Starter
            </button>
          ) : (
            <p className="mt-2 text-[12px] text-white/55">
              Starter is a PWA. Use your browser's <b className="text-white">Install app</b> / <b className="text-white">Add to Home Screen</b> to run it full-screen
              with its own icon.
            </p>
          )}
        </div>
      </div>
    </div>
  )
}
