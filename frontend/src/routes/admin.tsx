import { createFileRoute, Link } from '@tanstack/react-router'
import * as React from 'react'
import { BrandMark } from '~/components/Brand'
import { api } from '~/lib/api'
import type { AdminEvent, AdminUser } from '~/lib/api'
import type { AdminAnalytics } from '~/lib/api' // scaffold:analytics
import type { AdminToolCall } from '~/lib/api' // scaffold:agent
import { signOut } from '~/lib/auth'
import { formatApiError } from '~/lib/errors'
import { invalidateQueries, useQuery } from '~/lib/query'
import { seoHead } from '~/lib/seo'

export const Route = createFileRoute('/admin')({
  head: () => seoHead({ title: 'Admin — Starter', description: 'Owner-only operator console.', path: '/admin', robots: 'noindex, nofollow' }),
  component: AdminPage,
})

type LinkGroup = { group: string; items: { label: string; href: string; hint?: string; external?: boolean }[] }

const HELPFUL_LINKS: LinkGroup[] = [
  {
    group: 'Live checks',
    items: [
      { label: 'Landing page', href: '/', hint: 'Public /' },
      { label: 'API health', href: '/api/health', hint: 'Liveness' },
      { label: 'API readiness', href: '/api/ready', hint: 'Storage reachable' },
      { label: 'Privacy policy', href: '/privacy' },
      { label: 'Terms of service', href: '/terms' },
    ],
  },
  {
    group: 'Consoles',
    items: [
      { label: 'MongoDB Atlas', href: 'https://cloud.mongodb.com/', hint: 'Database & Agent Engine', external: true },
      { label: 'Google Cloud credentials', href: 'https://console.cloud.google.com/apis/credentials', hint: 'OAuth client IDs & secrets', external: true },
      { label: 'GitHub Actions', href: 'https://github.com/', hint: 'CI/CD runs for your repo', external: true },
      { label: 'DigitalOcean', href: 'https://cloud.digitalocean.com/', hint: 'Droplet & backups', external: true },
    ],
  },
]

function AdminShell({ children, me }: { children: React.ReactNode; me?: { isAdmin?: boolean; required?: boolean } | null }) {
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 border-b border-white/[0.06] bg-[#060913]/80 backdrop-blur-xl">
        <div className="mx-auto flex h-14 max-w-7xl items-center gap-2.5 px-4 sm:gap-3 sm:px-6">
          <Link to="/" className="flex shrink-0 items-center gap-2.5 no-underline" aria-label="Starter home">
            <BrandMark size={24} />
            <span className="text-[15px] font-black tracking-tight text-white">Starter</span>
          </Link>
          <span className="rounded-full border border-amber-300/25 bg-amber-400/[0.08] px-2 py-0.5 text-[9.5px] font-extrabold uppercase tracking-[0.12em] text-amber-200/85">
            Operator console
          </span>
          <div className="ml-auto flex items-center gap-2">
            {me?.isAdmin && (
              <button onClick={() => signOut(!!me.required)} className="btn btn-ghost px-2.5 py-1.5 text-[11.5px]">
                Sign out
              </button>
            )}
            <Link to="/" className="btn btn-ghost px-2.5 py-1.5 text-[11.5px] no-underline">
              ← App
            </Link>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-7xl px-4 py-7 sm:px-6 sm:py-9">{children}</main>
    </div>
  )
}

function AdminPage() {
  const { data: me, error: meError } = useQuery('auth-me', api.authMe)
  if (meError) {
    return (
      <AdminShell>
        <AccessCard title="Couldn’t check your session" body={formatApiError(meError)} />
      </AdminShell>
    )
  }
  if (!me) {
    return (
      <AdminShell>
        <div className="glass rounded-2xl p-6 text-[13px] text-white/55">Checking access…</div>
      </AdminShell>
    )
  }
  if (!me.isAdmin) {
    return (
      <AdminShell>
        <div data-testid="admin-denied">
          <AccessCard
            title="Owner access only"
            body={
              me.authenticated
                ? `You’re signed in as ${me.user?.email || 'an account'}, which isn’t an admin account. This console is restricted to the site owner.`
                : 'Sign in with an admin account to open the operator console.'
            }
            signedIn={!!me.authenticated}
            required={!!me.required}
          />
        </div>
      </AdminShell>
    )
  }
  return (
    <AdminShell me={me}>
      <AdminDashboard />
    </AdminShell>
  )
}

function AccessCard({ title, body, signedIn = false, required = false }: { title: string; body: string; signedIn?: boolean; required?: boolean }) {
  return (
    <div className="glass mx-auto mt-10 max-w-lg rounded-3xl p-7 text-center">
      <div className="text-[10.5px] font-extrabold uppercase tracking-[0.16em] text-amber-200/80">Restricted area</div>
      <h1 className="mt-2 text-2xl font-black tracking-tight text-white">{title}</h1>
      <p className="mx-auto mt-3 max-w-sm text-[13px] leading-relaxed text-white/60">{body}</p>
      <div className="mt-6 flex flex-wrap justify-center gap-2.5">
        {signedIn ? (
          <>
            <Link to="/" className="btn btn-primary px-4 py-2.5 text-[13px] no-underline">
              Go to dashboard →
            </Link>
            <button onClick={() => signOut(required)} className="btn btn-ghost px-4 py-2.5 text-[13px]">
              Sign out
            </button>
          </>
        ) : (
          <Link to="/login" className="btn btn-primary px-4 py-2.5 text-[13px] no-underline">
            Sign in →
          </Link>
        )}
      </div>
    </div>
  )
}

function Panel({ title, eyebrow, right, children, testId }: { title: string; eyebrow?: string; right?: React.ReactNode; children: React.ReactNode; testId?: string }) {
  return (
    <section data-testid={testId} className="glass relative rounded-2xl p-5 sm:p-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          {eyebrow && <div className="eyebrow">{eyebrow}</div>}
          <h2 className="mt-0.5 text-[17px] font-black tracking-tight text-white">{title}</h2>
        </div>
        {right}
      </div>
      <div className="mt-4">{children}</div>
    </section>
  )
}

function LoadError({ label, error, onRetry }: { label: string; error: unknown; onRetry: () => void }) {
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-xl border border-rose-400/15 bg-rose-500/[0.07] px-3.5 py-3 text-[12.5px] text-rose-200">
      <span>
        Couldn’t load {label}. {formatApiError(error)}
      </span>
      <button onClick={onRetry} className="btn btn-ghost px-3 py-1 text-[11.5px]">
        Retry
      </button>
    </div>
  )
}

function formatWhen(iso: string | undefined): string {
  if (!iso) return '—'
  const d = new Date(iso)
  if (Number.isNaN(d.getTime())) return iso
  return d.toLocaleString(undefined, { month: 'short', day: 'numeric', hour: '2-digit', minute: '2-digit' })
}

function StatCard({ label, value, sub, loading, tone = 'indigo' }: { label: string; value?: string | number; sub?: string; loading?: boolean; tone?: 'indigo' | 'violet' | 'emerald' | 'amber' | 'slate' }) {
  const tones: Record<string, string> = {
    indigo: 'from-indigo-500/20',
    violet: 'from-violet-500/20',
    emerald: 'from-emerald-500/15',
    amber: 'from-amber-500/15',
    slate: 'from-white/[0.06]',
  }
  return (
    <div className="glass relative overflow-hidden rounded-2xl p-4" data-testid={`stat-${label.toLowerCase().replace(/\s+/g, '-')}`}>
      <div className={`pointer-events-none absolute inset-0 bg-gradient-to-br ${tones[tone]} to-transparent opacity-70`} aria-hidden="true" />
      <div className="relative">
        <div className="text-[10px] font-extrabold uppercase tracking-[0.13em] text-white/45">{label}</div>
        <div className="mt-1.5 text-2xl font-black tabular tracking-tight text-white">{loading ? '…' : (value ?? '—')}</div>
        {sub && <div className="mt-0.5 text-[10.5px] leading-snug text-white/40">{sub}</div>}
      </div>
    </div>
  )
}

function AdminDashboard() {
  const [days, setDays] = React.useState(7) // scaffold:analytics
  const overviewQ = useQuery('admin-overview', api.adminOverview)
  const usersQ = useQuery('admin-users', api.adminUsers)
  const analyticsQ = useQuery(`admin-analytics:${days}`, () => api.adminAnalytics(days), { staleMs: 15_000 }) // scaffold:analytics
  const eventsQ = useQuery('admin-events', () => api.adminEvents({ limit: 50 }))
  const toolCallsQ = useQuery('admin-tool-calls', () => api.adminToolCalls({ limit: 50 })) // scaffold:agent
  const refresh = () => invalidateQueries('admin-')

  const overview = overviewQ.data
  const users: AdminUser[] = usersQ.data?.users ?? []
  const analytics: AdminAnalytics | undefined = analyticsQ.data // scaffold:analytics
  const events: AdminEvent[] = eventsQ.data?.events ?? []
  const calls: AdminToolCall[] = toolCallsQ.data?.calls ?? [] // scaffold:agent

  return (
    <div data-testid="admin-dashboard" className="space-y-5">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <div className="eyebrow">Owner only</div>
          <h1 className="gradient-text mt-1 text-3xl font-black tracking-tight sm:text-4xl">Admin console</h1>
          <p className="mt-2 max-w-2xl text-[13px] leading-relaxed text-white/55">
            Live operations view for Starter — accounts, domain events and platform health. Contains personal data; don’t share this page or its API.
          </p>
        </div>
        <button onClick={refresh} className="btn btn-ghost px-3.5 py-2 text-[12px]">
          ↻ Refresh data
        </button>
      </div>

      <section data-testid="admin-stats" className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
        {overviewQ.error && (
          <div className="col-span-full">
            <LoadError label="overview" error={overviewQ.error} onRetry={overviewQ.reload} />
          </div>
        )}
        <StatCard label="Users" value={overview?.counts.users} loading={!overview} sub="registered accounts" tone="indigo" />
        <StatCard label="Items" value={overview?.counts.items} loading={!overview} sub="across all tenants" tone="violet" />
        <StatCard label="Domain events" value={overview?.counts.events} loading={!overview} sub="audit log rows" tone="amber" />
        <StatCard label="Analytics events" value={overview?.counts.analytics_events} loading={!overview} sub={`${overview?.analyticsRetentionDays ?? 180}d retention`} tone="emerald" /> {/* scaffold:analytics */}
        <StatCard label="Agent tool calls" value={overview?.counts.agent_tool_calls} loading={!overview} sub="audited tool invocations" tone="violet" /> {/* scaffold:agent */}
        <StatCard label="Storage" value={overview?.storage} loading={!overview} sub={overview ? `schema v${overview.schemaVersion}${overview.authRequired ? ' · auth on' : ''}` : ''} tone="slate" />
      </section>

      <div className="grid gap-4 lg:grid-cols-2">
        {/* scaffold:analytics:start */}
        <Panel
          title="Analytics"
          eyebrow={`Last ${days} days · UTC`}
          testId="admin-analytics"
          right={
            <div className="flex items-center gap-1">
              {[7, 30, 90].map((d) => (
                <button key={d} onClick={() => setDays(d)} className={`btn btn-sm ${days === d ? 'btn-primary' : 'btn-ghost'}`}>
                  {d}d
                </button>
              ))}
            </div>
          }
        >
          {analyticsQ.error ? (
            <LoadError label="analytics" error={analyticsQ.error} onRetry={analyticsQ.reload} />
          ) : !analytics ? (
            <p className="text-[12.5px] text-white/45">Loading analytics…</p>
          ) : (
            <div className="space-y-4">
              <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
                {(
                  [
                    ['Visitors', analytics.totals.visitors],
                    ['Pageviews', analytics.totals.pageviews],
                    ['Product events', analytics.totals.events],
                    ['Signed-in events', analytics.totals.signedInEvents],
                  ] as [string, number][]
                ).map(([label, value]) => (
                  <div key={label} className="glass-soft rounded-xl p-3">
                    <div className="text-[10px] font-extrabold uppercase tracking-[0.12em] text-white/40">{label}</div>
                    <div className="mt-1 text-xl font-black tabular text-white">{value}</div>
                  </div>
                ))}
              </div>
              {analytics.pages.length > 0 && (
                <div>
                  <div className="eyebrow">Top pages</div>
                  <ul className="mt-2 space-y-1">
                    {analytics.pages.slice(0, 6).map((p) => (
                      <li key={p.path} className="flex items-center justify-between gap-3 text-[12px]">
                        <span className="truncate font-mono text-white/70">{p.path}</span>
                        <span className="tabular shrink-0 text-white/45">
                          {p.pageviews} views · {p.visitors} visitors
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {Object.keys(analytics.eventCounts).length > 0 && (
                <div>
                  <div className="eyebrow">Events</div>
                  <div className="mt-2 flex flex-wrap gap-1.5">
                    {Object.entries(analytics.eventCounts).map(([name, count]) => (
                      <span key={name} className="pill">
                        {name} <b className="tabular text-white">{count}</b>
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          )}
        </Panel>
        {/* scaffold:analytics:end */}

        <Panel title="Accounts" eyebrow="All tenants" testId="admin-users">
          {usersQ.error ? (
            <LoadError label="users" error={usersQ.error} onRetry={usersQ.reload} />
          ) : !usersQ.data ? (
            <p className="text-[12.5px] text-white/45">Loading accounts…</p>
          ) : users.length === 0 ? (
            <p className="text-[12.5px] text-white/45">No accounts yet.</p>
          ) : (
            <div className="max-h-80 overflow-y-auto">
              <table className="w-full text-left text-[12px]">
                <thead className="text-[10px] uppercase tracking-[0.12em] text-white/35">
                  <tr>
                    <th className="pb-2 font-extrabold">Account</th>
                    <th className="pb-2 font-extrabold">Sign-in</th>
                    <th className="pb-2 text-right font-extrabold">Items</th>
                    <th className="pb-2 text-right font-extrabold">Sessions</th>
                    <th className="pb-2 text-right font-extrabold">Created</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-white/[0.06]">
                  {users.map((u) => (
                    <tr key={u.id}>
                      <td className="py-2 pr-3">
                        <div className="font-bold text-white/85">{u.name || u.email}</div>
                        <div className="text-[11px] text-white/45">{u.email}</div>
                      </td>
                      <td className="py-2 pr-3 text-[11px] text-white/55">{u.hasPassword ? 'Email' : ''}{u.providers.length ? `${u.hasPassword ? ' · ' : ''}${u.providers.join(', ')}` : ''}</td>
                      <td className="tabular py-2 text-right text-white/70">{u.items}</td>
                      <td className="tabular py-2 text-right text-white/70">{u.sessions}</td>
                      <td className="py-2 text-right text-[11px] text-white/45">{formatWhen(u.createdAt)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </Panel>

        <Panel title="Domain events" eyebrow="Append-only audit log" testId="admin-events">
          {eventsQ.error ? (
            <LoadError label="events" error={eventsQ.error} onRetry={eventsQ.reload} />
          ) : events.length === 0 ? (
            <p className="text-[12.5px] text-white/45">No events recorded yet.</p>
          ) : (
            <ul className="max-h-80 divide-y divide-white/[0.06] overflow-y-auto">
              {events.map((e) => (
                <li key={e.id} className="flex items-baseline gap-3 py-2 text-[12px]">
                  <span className="rounded-md border border-indigo-400/25 bg-indigo-500/[0.12] px-1.5 py-0.5 text-[10.5px] font-bold text-indigo-200">{e.type}</span>
                  <span className="min-w-0 flex-1 truncate text-white/50">{e.userEmail || '—'}</span>
                  <span className="tabular shrink-0 text-[11px] text-white/40">{formatWhen(e.at)}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>

        {/* scaffold:agent:start */}
        <Panel title="Agent tool calls" eyebrow="Tenant-scoped audit trail" testId="admin-tool-calls">
          {toolCallsQ.error ? (
            <LoadError label="tool calls" error={toolCallsQ.error} onRetry={toolCallsQ.reload} />
          ) : calls.length === 0 ? (
            <p className="text-[12.5px] text-white/45">No agent tool calls recorded yet.</p>
          ) : (
            <ul className="max-h-80 divide-y divide-white/[0.06] overflow-y-auto">
              {calls.map((c) => (
                <li key={c.id} className="flex items-baseline gap-3 py-2 text-[12px]">
                  <span className={`rounded-md border px-1.5 py-0.5 text-[10.5px] font-bold ${c.ok ? 'border-emerald-400/25 bg-emerald-500/10 text-emerald-200' : 'border-rose-400/25 bg-rose-500/10 text-rose-200'}`}>
                    {c.tool}
                  </span>
                  <span className="min-w-0 flex-1 truncate text-white/50">{c.userEmail || '—'}</span>
                  <span className="tabular shrink-0 text-[11px] text-white/40">{formatWhen(c.at)}</span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
        {/* scaffold:agent:end */}
      </div>

      <section data-testid="admin-links">
        <div className="mb-2.5 flex items-center justify-between gap-2">
          <h2 className="text-[12px] font-extrabold uppercase tracking-[0.13em] text-white/45">Helpful links</h2>
          <span className="text-[11px] text-white/30">external consoles open in a new tab</span>
        </div>
        <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
          {HELPFUL_LINKS.map((group) => (
            <div key={group.group} className="glass-soft rounded-2xl p-4">
              <div className="text-[10.5px] font-extrabold uppercase tracking-[0.13em] text-indigo-200/75">{group.group}</div>
              <ul className="mt-2.5 space-y-1.5">
                {group.items.map((item) => (
                  <li key={item.label}>
                    <a href={item.href} {...(item.external ? { target: '_blank', rel: 'noreferrer' } : {})} className="group block rounded-lg px-2 py-1.5 no-underline transition hover:bg-white/[0.05]">
                      <span className="flex items-center gap-1.5 text-[12.5px] font-bold text-white/80 group-hover:text-white">
                        {item.label}
                        {item.external && (
                          <span aria-hidden="true" className="text-[10px] text-white/30">
                            ↗
                          </span>
                        )}
                      </span>
                      {item.hint && <span className="mt-0.5 block text-[10.5px] leading-snug text-white/35">{item.hint}</span>}
                    </a>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>
    </div>
  )
}
