import { Link } from '@tanstack/react-router'
import * as React from 'react'
import { api } from '~/lib/api'
import { track } from '~/lib/analytics' // scaffold:analytics
import { formatAuthError } from '~/lib/auth'
import { bus } from '~/lib/bus'
import { clearQueryCache, useQuery } from '~/lib/query'
import { clearToken, setToken } from '~/lib/token'

const PROVIDER_LABELS: Record<string, string> = { google: 'Google', apple: 'Apple' }

/**
 * Settings → Account. Local-first users see a nudge to sign in; signed-in users can
 * set/change a password (social-only accounts start without one) or delete the account.
 */
export function AccountSettings() {
  const { data: me, reload } = useQuery('auth-me', api.authMe)
  const [current, setCurrent] = React.useState('')
  const [next, setNext] = React.useState('')
  const [confirm, setConfirm] = React.useState('')
  const [pwBusy, setPwBusy] = React.useState(false)
  const [pwMsg, setPwMsg] = React.useState<{ ok: boolean; text: string } | null>(null)
  const [delPassword, setDelPassword] = React.useState('')
  const [delBusy, setDelBusy] = React.useState(false)
  const [delError, setDelError] = React.useState('')

  if (!me) return null

  if (!me.authenticated || me.mode !== 'session') {
    if (me.mode === 'service') return null
    return (
      <div className="glass-soft relative mt-5 flex flex-wrap items-center justify-between gap-3 rounded-2xl p-5">
        <div>
          <div className="eyebrow">Account</div>
          <p className="mt-1 text-[13px] font-bold text-white/85">You're using the local workspace on this device.</p>
          <p className="mt-1 text-[12px] leading-relaxed text-white/50">
            Sign in with email, Google or Apple to get a private account and keep the local workspace untouched.
          </p>
        </div>
        <Link to="/login" className="btn btn-ghost px-4 py-2.5 text-[12.5px] no-underline">
          Sign in <span aria-hidden="true">→</span>
        </Link>
      </div>
    )
  }

  const user = me.user
  const hasPassword = !!user?.hasPassword
  const providers = user?.providers ?? []

  const changePassword = async (e: React.FormEvent) => {
    e.preventDefault()
    setPwMsg(null)
    if (next.length < 8) {
      setPwMsg({ ok: false, text: 'New password must be at least 8 characters long.' })
      return
    }
    if (next !== confirm) {
      setPwMsg({ ok: false, text: "The new passwords don't match." })
      return
    }
    setPwBusy(true)
    try {
      const res = await api.changePassword(hasPassword ? current : '', next)
      // password change revokes every old session and returns a fresh token for this tab
      setToken(res.token)
      setCurrent('')
      setNext('')
      setConfirm('')
      setPwMsg({ ok: true, text: hasPassword ? 'Password changed. Other sessions were signed out.' : 'Password set. You can now sign in with email and password too.' })
      reload()
    } catch (err) {
      setPwMsg({ ok: false, text: formatAuthError(err) })
    } finally {
      setPwBusy(false)
    }
  }

  const deleteAccount = async (e: React.FormEvent) => {
    e.preventDefault()
    setDelError('')
    const ok = window.confirm('Delete your account? This permanently removes your account and every item, message and note in it. This cannot be undone.')
    if (!ok) return
    setDelBusy(true)
    try {
      await api.deleteAccount(hasPassword ? delPassword : '')
      track('account_deleted') // scaffold:analytics
      clearToken()
      clearQueryCache()
      bus.emit('refresh')
      window.location.assign('/')
    } catch (err) {
      setDelError(formatAuthError(err))
      setDelBusy(false)
    }
  }

  return (
    <div className="glass relative mt-5 rounded-2xl p-6" data-testid="account-settings">
      <div className="eyebrow">Account</div>
      <div className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1.5">
        <span className="text-[15px] font-black tracking-tight text-white">{user?.name || user?.email}</span>
        <span className="text-[12px] text-white/45">{user?.email}</span>
      </div>
      <div className="mt-2.5 flex flex-wrap gap-1.5">
        {providers.map((p) => (
          <span key={p} className="rounded-md border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[10.5px] font-bold text-white/65">
            {PROVIDER_LABELS[p] ?? p}
          </span>
        ))}
        {hasPassword && (
          <span className="rounded-md border border-white/10 bg-white/[0.04] px-2 py-0.5 text-[10.5px] font-bold text-white/65">Email &amp; password</span>
        )}
      </div>

      <form onSubmit={changePassword} className="mt-5 space-y-3 border-t border-white/[0.06] pt-5">
        <div className="text-[12.5px] font-bold text-white/80">{hasPassword ? 'Change password' : 'Set a password'}</div>
        {!hasPassword && (
          <p className="text-[11.5px] leading-relaxed text-white/45">
            This account was created with {providers.map((p) => PROVIDER_LABELS[p] ?? p).join(' / ') || 'a social provider'}. Add a password to sign in with email as
            well.
          </p>
        )}
        <div className="grid gap-3 sm:grid-cols-2">
          {hasPassword && (
            <label className="block sm:col-span-2">
              <span className="text-[12px] font-bold text-white/70">Current password</span>
              <input
                type="password"
                required
                value={current}
                onChange={(e) => setCurrent(e.target.value)}
                autoComplete="current-password"
                placeholder="Current password"
                className="input mt-1.5"
              />
            </label>
          )}
          <label className="block">
            <span className="text-[12px] font-bold text-white/70">New password</span>
            <input
              type="password"
              required
              minLength={8}
              value={next}
              onChange={(e) => setNext(e.target.value)}
              autoComplete="new-password"
              placeholder="New password (min 8 characters)"
              className="input mt-1.5"
            />
          </label>
          <label className="block">
            <span className="text-[12px] font-bold text-white/70">Confirm new password</span>
            <input
              type="password"
              required
              minLength={8}
              value={confirm}
              onChange={(e) => setConfirm(e.target.value)}
              autoComplete="new-password"
              placeholder="Repeat new password"
              className="input mt-1.5"
            />
          </label>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <button type="submit" disabled={pwBusy} className="btn btn-ghost px-4 py-2 text-[12.5px]">
            {pwBusy ? 'Saving…' : hasPassword ? 'Change password' : 'Set password'}
          </button>
          {pwMsg && <span className={`text-[11.5px] ${pwMsg.ok ? 'text-emerald-300' : 'text-rose-300'}`}>{pwMsg.text}</span>}
        </div>
      </form>

      <form onSubmit={deleteAccount} className="mt-5 space-y-3 border-t border-white/[0.06] pt-5">
        <div className="text-[12.5px] font-bold text-rose-200/85">Delete account</div>
        <p className="text-[11.5px] leading-relaxed text-white/45">
          Removes your account and every item, message, note and setting in it. The local workspace is not touched.
        </p>
        <div className="flex flex-wrap items-end gap-3">
          {hasPassword && (
            <label className="block min-w-[200px] flex-1">
              <span className="text-[12px] font-bold text-white/70">Confirm your password</span>
              <input
                type="password"
                required
                value={delPassword}
                onChange={(e) => setDelPassword(e.target.value)}
                autoComplete="current-password"
                placeholder="Confirm your password"
                className="input mt-1.5"
              />
            </label>
          )}
          <button type="submit" disabled={delBusy} className="btn px-4 py-2 text-[12.5px] text-rose-200" style={{ background: 'rgba(251,113,133,0.1)', border: '1px solid rgba(251,113,133,0.25)' }}>
            {delBusy ? 'Deleting…' : 'Delete account'}
          </button>
        </div>
        {delError && (
          <p role="alert" className="text-[11.5px] text-rose-300">
            {delError}
          </p>
        )}
      </form>
    </div>
  )
}
