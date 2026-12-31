import { createFileRoute, redirect } from '@tanstack/react-router'
import { AgentPage } from '~/components/AgentPage'
import { api } from '~/lib/api'
import { queryOptions } from '~/lib/query'
import { seoHead } from '~/lib/seo'

export const Route = createFileRoute('/agent')({
  beforeLoad: async () => {
    const me = await api.authMe()
    if (me.required && !me.authenticated) throw redirect({ to: '/login' })
  },
  loader: async ({ context }) => {
    await context.queryClient.ensureQueryData(queryOptions('auth-me', api.authMe))
    return null
  },
  head: () =>
    seoHead({
      title: 'Agent — Starter',
      description: 'Chat with your workspace agent.',
      path: '/agent',
      robots: 'noindex, nofollow',
    }),
  component: AgentPage,
})
