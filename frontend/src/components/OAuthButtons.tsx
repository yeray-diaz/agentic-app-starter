import { api, type OAuthProviderInfo, type OAuthProvidersInfo } from '~/lib/api'
import { track } from '~/lib/analytics' // scaffold:analytics

function GoogleIcon() {
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" aria-hidden="true">
      <path fill="#4285F4" d="M23.5 12.27c0-.85-.08-1.67-.22-2.45H12v4.64h6.45a5.52 5.52 0 0 1-2.39 3.62v3h3.86c2.26-2.08 3.58-5.15 3.58-8.81z" />
      <path fill="#34A853" d="M12 24c3.24 0 5.96-1.07 7.95-2.91l-3.86-3c-1.07.72-2.44 1.15-4.09 1.15-3.14 0-5.8-2.12-6.75-4.97H1.26v3.1A12 12 0 0 0 12 24z" />
      <path fill="#FBBC05" d="M5.25 14.27a7.2 7.2 0 0 1 0-4.54v-3.1H1.26a12 12 0 0 0 0 10.74l3.99-3.1z" />
      <path fill="#EA4335" d="M12 4.77c1.77 0 3.35.61 4.6 1.8l3.42-3.42C17.95 1.19 15.24 0 12 0A12 12 0 0 0 1.26 6.63l3.99 3.1C6.2 6.88 8.86 4.77 12 4.77z" />
    </svg>
  )
}

function AppleIcon() {
  return (
    <svg width="17" height="17" viewBox="0 0 24 24" aria-hidden="true">
      <path
        fill="#fff"
        d="M16.37 12.78c.03 3.2 2.81 4.27 2.84 4.28-.02.08-.44 1.52-1.46 3-.88 1.29-1.79 2.57-3.23 2.6-1.41.03-1.87-.84-3.48-.84-1.62 0-2.12.81-3.46.87-1.39.05-2.45-1.39-3.33-2.67C2.44 17.1.99 12.6 2.84 9.58a5.16 5.16 0 0 1 4.35-2.64c1.36-.03 2.65.92 3.48.92.83 0 2.39-1.13 4.03-.97.69.03 2.61.28 3.85 2.1-.1.06-2.3 1.34-2.27 3.99l.09-.2zM13.6 4.98c.74-.89 1.23-2.13 1.1-3.37-1.06.04-2.35.71-3.11 1.6-.68.79-1.28 2.05-1.12 3.26 1.18.09 2.39-.6 3.13-1.49z"
      />
    </svg>
  )
}

function ProviderButton({ p }: { p: OAuthProviderInfo }) {
  const label = `Continue with ${p.label}`
  const disabled = !p.enabled
  return (
    <button
      type="button"
      disabled={disabled}
      onClick={() => {
        track('oauth_clicked', { provider: p.id, dev: p.dev }) // scaffold:analytics
        window.location.assign(api.oauthStartUrl(p.id))
      }}
      className="btn btn-oauth w-full"
      title={disabled ? `${p.label} sign-in isn't configured on this server` : p.dev ? `Dev mode: simulated ${p.label} sign-in` : label}
      aria-label={p.dev ? `${label} (dev mode)` : label}
    >
      {p.id === 'google' ? <GoogleIcon /> : p.id === 'apple' ? <AppleIcon /> : null}
      <span>{label}</span>
      {p.dev && (
        <span className="ml-0.5 rounded-md border border-amber-300/25 bg-amber-400/10 px-1.5 py-0.5 text-[9.5px] font-extrabold uppercase tracking-[0.1em] text-amber-200/90">
          Dev
        </span>
      )}
      {disabled && <span className="ml-0.5 text-[10px] font-semibold text-white/35">not configured</span>}
    </button>
  )
}

/**
 * "Continue with Google / Apple" buttons. Providers are enabled server-side when their OAuth
 * credentials are configured, or simulated when the backend runs with STARTER_OAUTH_DEV=1.
 */
export function OAuthButtons({ info }: { info?: OAuthProvidersInfo }) {
  if (!info) {
    return (
      <div className="space-y-2.5" aria-hidden="true">
        <div className="btn btn-oauth w-full opacity-40" />
        <div className="btn btn-oauth w-full opacity-40" />
      </div>
    )
  }
  const devProviders = info.providers.filter((p) => p.dev && p.enabled)
  const noneEnabled = info.providers.every((p) => !p.enabled)
  return (
    <div>
      <div className="flex flex-col gap-2.5">
        {info.providers.map((p) => (
          <ProviderButton key={p.id} p={p} />
        ))}
      </div>
      {devProviders.length > 0 && (
        <p className="mt-2.5 rounded-lg border border-amber-300/15 bg-amber-400/[0.06] px-3 py-2 text-[11px] leading-relaxed text-amber-100/70">
          <b className="font-bold text-amber-200/90">Dev sign-in is on.</b> {devProviders.map((p) => p.label).join(' & ')} {devProviders.length > 1 ? 'are' : 'is'} simulated on this
          server — no real provider is contacted and no credentials are needed.
        </p>
      )}
      {noneEnabled && (
        <p className="mt-2.5 text-[11px] leading-relaxed text-white/40">
          Social sign-in isn’t configured on this server yet. Add Google/Apple OAuth credentials (or set{' '}
          <code className="rounded bg-white/[0.06] px-1 py-0.5 text-[10.5px] text-white/60">STARTER_OAUTH_DEV=1</code> for local development) to enable these
          buttons.
        </p>
      )}
    </div>
  )
}
