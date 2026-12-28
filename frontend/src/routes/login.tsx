import { createFileRoute, Link } from '@tanstack/react-router'
import * as React from 'react'
import { OAuthButtons } from '~/components/OAuthButtons' // scaffold:oauth
import { BrandMark } from '~/components/Brand'
import { api } from '~/lib/api'
import { track } from '~/lib/analytics' // scaffold:analytics
import { formatAuthError, signOut } from '~/lib/auth'
import { bus } from '~/lib/bus'
import { clearQueryCache, useQuery } from '~/lib/query'
import { seoHead } from '~/lib/seo'
import { clearToken, setToken } from '~/lib/token'
import { detectedTimezone } from '~/lib/timezone'

export const Route = createFileRoute('/login')({
  head: () =>
    seoHead({
      title: 'Sign in — Starter',
      description: 'Sign in or create your Starter account to open your private workspace.',
      path: '/login',
      robots: 'noindex, follow',
    }),
  validateSearch: (search: Record<string, unknown>): { mode?: 'register' } => (search.mode === 'register' ? { mode: 'register' } : {}),
  component: LoginPage,
})

// scaffold:oauth:start
/** Provider callback errors arrive as ?oauth_error=<code> (never as raw provider text). */
const OAUTH_ERRORS: Record<string, string> = {
  cancelled: 'Sign-in was cancelled.',
  expired: 'That sign-in link expired. Please try again.',
  invalid_state: 'That sign-in link expired or was already used. Please try again.',
  unverified: "Your email isn't verified with that provider. Verify it there, then try again.",
  no_email: "We couldn't get an email address from that provider. Try another sign-in method.",
  account_exists: 'An account with this email already exists. Sign in with your email and password instead.',
  registration_closed: 'Registration is closed on this server — ask the owner for access.',
  invalid_email: 'Enter a valid email address.',
  unavailable: "That sign-in provider isn't configured on this server.",
  unknown_provider: "That sign-in provider isn't supported.",
  failed: 'Sign-in failed. Please try again.',
}
// scaffold:oauth:end

function LoginPage() {
  const search = Route.useSearch()
  const [mode, setMode] = React.useState<'login' | 'register'>(search.mode === 'register' ? 'register' : 'login')
  const [email, setEmail] = React.useState('')
  const [password, setPassword] = React.useState('')
  const [name, setName] = React.useState('')
  const [busy, setBusy] = React.useState(false)
  const [error, setError] = React.useState('')
  const { data: me } = useQuery('auth-me', api.authMe)
  const { data: providers } = useQuery('auth-providers', api.authProviders) // scaffold:oauth

  // scaffold:oauth:start
  // OAuth callback: the backend redirects here with #oauth_token=<token> (fragment → never
  // logged or leaked via Referer) or ?oauth_error=<code>. Consume it once, then clean the URL.
  React.useEffect(() => {
    if (typeof window === 'undefined') return
    const hash = window.location.hash
    if (hash.startsWith('#oauth_token=')) {
      const token = decodeURIComponent(hash.slice('#oauth_token='.length))
      window.history.replaceState(null, '', window.location.pathname)
      if (token) {
        setToken(token)
        track('auth_completed', { method: 'oauth', mode: 'oauth' }) // scaffold:analytics
        clearQueryCache()
        bus.emit('refresh')
        window.location.assign('/')
        return
      }
    }
    const params = new URLSearchParams(window.location.search)
    const code = params.get('oauth_error')
    if (code) {
      setError(OAUTH_ERRORS[code] ?? OAUTH_ERRORS.failed)
      params.delete('oauth_error')
      const rest = params.toString()
      window.history.replaceState(null, '', window.location.pathname + (rest ? `?${rest}` : '') + hash)
    }
  }, [])
  // scaffold:oauth:end

  React.useEffect(() => {
    if (me?.mode === 'invalid') {
      clearToken()
      clearQueryCache()
    }
  }, [me])

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    setBusy(true)
    setError('')
    try {
      const res =
        mode === 'login'
          ? await api.authLogin({ email: email.trim(), password })
          : await api.authRegister({
              email: email.trim(),
              password,
              name: name.trim(),
              timezone: detectedTimezone(),
            })
      setToken(res.token)
      track('auth_completed', { method: 'email', mode }) // scaffold:analytics
      clearQueryCache()
      bus.emit('refresh')
      window.location.assign('/')
    } catch (err) {
      setError(formatAuthError(err))
      setBusy(false)
    }
  }

  const tab = (m: 'login' | 'register', label: string) => (
    <button
      type="button"
      onClick={() => {
        setMode(m)
        setError('')
        track('auth_tab_switched', { mode: m }) // scaffold:analytics
      }}
      className={`rounded-lg px-4 py-1.5 text-[12.5px] font-bold transition ${
        mode === m ? 'bg-gradient-to-r from-indigo-500 to-violet-500 text-white shadow-[0_6px_18px_-8px_rgba(99,102,241,0.9)]' : 'text-white/55 hover:bg-white/[0.06] hover:text-white/90'
      }`}
    >
      {label}
    </button>
  )

  const required = !!me?.required

  return (
    <div className="flex min-h-screen flex-col">
      <header className="flex h-14 items-center px-5">
        <Link to="/" className="flex items-center gap-2.5 no-underline">
          <BrandMark />
          <span className="text-[15px] font-black tracking-tight text-white">Starter</span>
        </Link>
      </header>

      <div className="relative flex flex-1 items-center justify-center px-4 pb-16">
        <div className="glow -top-10 left-1/2 h-72 w-96 -translate-x-1/2" style={{ background: 'rgba(99,102,241,0.35)' }} />

        <div className="glass relative w-full max-w-md rounded-3xl p-7">
          {me?.authenticated ? (
            <>
              <div className="eyebrow">Account</div>
              <h1 className="gradient-text mt-1 text-[28px] font-black leading-tight tracking-tight">You're signed in.</h1>
              <p className="mt-3 text-[13px] text-white/60">
                Signed in as <b className="text-white">{me.user?.name || me.user?.email || 'service account'}</b>
                {me.user?.email ? ` · ${me.user.email}` : ''}
              </p>
              <div className="mt-6 flex flex-wrap gap-2">
                <Link to="/" className="btn btn-primary px-4 py-2.5 no-underline">
                  Go to dashboard →
                </Link>
                <button onClick={() => signOut(required)} className="btn btn-ghost px-4 py-2.5">
                  Sign out
                </button>
              </div>
            </>
          ) : (
            <>
              <div className="eyebrow">Account</div>
              <h1 className="gradient-text mt-1 text-[28px] font-black leading-tight tracking-tight">
                {mode === 'login' ? 'Welcome back.' : 'Create your account.'}
              </h1>
              <p className="mt-2 text-[13px] leading-relaxed text-white/55">
                {required
                  ? 'Sign in to continue to your private workspace.'
                  : 'Accounts are optional on this local-first install — you can keep using Starter on this device without one. Signing in switches you to that account’s private workspace.'}
              </p>

              {/* scaffold:oauth:start */}
              <div className="mt-6">
                <OAuthButtons info={providers} />
              </div>

              <div className="my-5 flex items-center gap-3" aria-hidden="true">
                <span className="h-px flex-1 bg-white/[0.08]" />
                <span className="text-[10.5px] font-bold uppercase tracking-[0.14em] text-white/35">or with email</span>
                <span className="h-px flex-1 bg-white/[0.08]" />
              </div>
              {/* scaffold:oauth:end */}

              <div className="inline-flex items-center gap-1 rounded-xl border border-white/[0.07] bg-white/[0.03] p-1">
                {tab('login', 'Sign in')}
                {tab('register', 'Create account')}
              </div>

              {error && (
                <p role="alert" className="mt-4 rounded-lg border border-rose-400/15 bg-rose-500/[0.08] px-3 py-2 text-[12px] leading-relaxed text-rose-200">
                  {error}
                </p>
              )}

              <form onSubmit={submit} className="mt-4 space-y-3.5">
                {mode === 'register' && (
                  <label className="block">
                    <span className="text-[12px] font-bold text-white/70">Name (optional)</span>
                    <input value={name} onChange={(e) => setName(e.target.value)} autoComplete="name" placeholder="What should Starter call you?" className="input mt-1.5" />
                  </label>
                )}
                <label className="block">
                  <span className="text-[12px] font-bold text-white/70">Email</span>
                  <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" placeholder="you@example.com" className="input mt-1.5" />
                </label>
                <label className="block">
                  <span className="text-[12px] font-bold text-white/70">Password</span>
                  <input
                    type="password"
                    required
                    minLength={mode === 'register' ? 8 : undefined}
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    autoComplete={mode === 'login' ? 'current-password' : 'new-password'}
                    placeholder={mode === 'register' ? 'At least 8 characters' : '••••••••'}
                    className="input mt-1.5"
                  />
                </label>
                <button type="submit" disabled={busy} className="btn btn-primary w-full py-2.5 text-[13.5px]">
                  {busy ? 'Just a second…' : mode === 'login' ? 'Sign in →' : 'Create account →'}
                </button>
                {mode === 'register' && (
                  <p className="text-[11px] leading-relaxed text-white/40">
                    Your account starts empty and private — nothing here is shared with the local workspace.
                  </p>
                )}
              </form>

              {!required && (
                <a href="/" className="mt-5 inline-block text-[12px] font-semibold text-white/45 no-underline transition hover:text-white/80">
                  ← Continue without an account
                </a>
              )}

              <p className="mt-5 text-center text-[11px] leading-relaxed text-white/40">
                By continuing you agree to our{' '}
                <Link to="/terms" className="font-semibold text-white/60 underline decoration-white/20 underline-offset-2 transition hover:text-white">
                  Terms of Service
                </Link>{' '}
                and acknowledge our{' '}
                <Link to="/privacy" className="font-semibold text-white/60 underline decoration-white/20 underline-offset-2 transition hover:text-white">
                  Privacy Policy
                </Link>
                .
              </p>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
