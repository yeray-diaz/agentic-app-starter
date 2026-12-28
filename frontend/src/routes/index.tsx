import { createFileRoute } from '@tanstack/react-router'
import { Dashboard } from '~/components/Dashboard'
import { Landing } from '~/components/Landing'
import { useQuery } from '~/lib/query'
import { seoHead } from '~/lib/seo'
import { getToken } from '~/lib/token'

type BootAuthState = { authenticated: boolean; mode: string; required: boolean; user: unknown; isAdmin?: boolean }

/** Tiny auth probe for `/` only: avoids pulling the full API/zod bundle into the landing page. */
async function fetchBootAuthState(): Promise<BootAuthState> {
  const token = getToken()
  const res = await fetch('/api/auth/me', { headers: token ? { authorization: `Bearer ${token}` } : {} })
  if (!res.ok) throw new Error(`auth check failed (${res.status})`)
  return res.json()
}

export const Route = createFileRoute('/')({
  head: () =>
    seoHead({
      title: 'Starter — a production-grade agentic app starter',
      description:
        'A production-grade agentic app: accounts and tenancy, an admin console, first-party analytics, a generic LangGraph agent on Atlas Agent Engine and a deployable Docker stack.',
      path: '/',
    }),
  component: HomePage,
})

/**
 * `/` is public: anonymous visitors on an auth-required deployment see the landing page, while
 * signed-in accounts (and local-first installs without auth) get the dashboard workspace.
 */
function HomePage() {
  const { data: me } = useQuery('auth-me', fetchBootAuthState)
  // While the auth probe is in flight (and during static prerender) show the landing page so the
  // pre-rendered `/` HTML contains the real marketing content for SEO; signed-in users flip to the
  // dashboard as soon as the probe resolves.
  if (me && (!me.required || me.authenticated)) {
    return <Dashboard />
  }
  return <Landing />
}
