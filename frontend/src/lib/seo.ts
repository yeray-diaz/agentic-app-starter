/** Shared SEO / social metadata for the public pages. Branding placeholders live here. */
export const SITE_URL = 'https://app.example.com'
export const SITE_NAME = 'Starter'
export const SITE_TITLE = 'Starter — a production-grade agentic app starter'
export const SITE_DESCRIPTION =
  'A production-grade agentic app: FastAPI, TanStack Start, accounts and tenancy, an admin console, first-party analytics, a generic LangGraph agent on Atlas Agent Engine and a deployable Docker stack.'
export const OG_IMAGE = `${SITE_URL}/icon-512.png`
export const OG_IMAGE_ALT = 'Starter — agentic full-stack app starter'

export function seoHead(opts: { title: string; description: string; path: string; robots?: string; type?: string }) {
  const url = `${SITE_URL}${opts.path}`
  return {
    meta: [
      { title: opts.title },
      { name: 'description', content: opts.description },
      ...(opts.robots ? [{ name: 'robots', content: opts.robots }] : []),
      { property: 'og:type', content: opts.type ?? 'website' },
      { property: 'og:site_name', content: SITE_NAME },
      { property: 'og:title', content: opts.title },
      { property: 'og:description', content: opts.description },
      { property: 'og:url', content: url },
      { property: 'og:image', content: OG_IMAGE },
      { property: 'og:image:width', content: '512' },
      { property: 'og:image:height', content: '512' },
      { property: 'og:image:alt', content: OG_IMAGE_ALT },
      { property: 'og:locale', content: 'en_US' },
      { name: 'twitter:card', content: 'summary' },
      { name: 'twitter:title', content: opts.title },
      { name: 'twitter:description', content: opts.description },
      { name: 'twitter:image', content: OG_IMAGE },
    ],
    links: [{ rel: 'canonical', href: url }],
  }
}
