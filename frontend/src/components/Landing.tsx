import { Link } from '@tanstack/react-router'
import { BrandMark } from '~/components/Brand'
import { OG_IMAGE, SITE_DESCRIPTION, SITE_NAME, SITE_URL } from '~/lib/seo'

const FEATURES: { title: string; body: string }[] = [
  {
    title: 'Auth, tenancy & admin',
    body: 'Email/password accounts (PBKDF2, hashed sessions), Google and Apple sign-in with a pre-hijack guard, tenant-scoped data access, and an owner-only operator console.',
  },
  {
    title: 'Agent on Atlas Agent Engine',
    body: 'A generic LangGraph agent with a short-lived HS256 tool callback, durable sessions, structured JSON tasks and per-user long-term memory.',
  },
  {
    title: 'Ops that ship',
    body: 'Caddy with security headers and rate limits, three-container Docker Compose, backups, CI/CD, evals, uptime checks and a reusable scaffolding skill.',
  },
  {
    title: 'Bring your own domain',
    body: 'Ships with one tiny example resource, settings, push reminders and a read-only calendar integration. Replace the example with your own models and build.',
  },
]

const JSON_LD = JSON.stringify({
  '@context': 'https://schema.org',
  '@graph': [
    { '@type': 'WebSite', '@id': `${SITE_URL}/#website`, url: `${SITE_URL}/`, name: SITE_NAME, description: SITE_DESCRIPTION, inLanguage: 'en' },
    {
      '@type': 'WebApplication',
      '@id': `${SITE_URL}/#app`,
      name: SITE_NAME,
      url: `${SITE_URL}/`,
      description: SITE_DESCRIPTION,
      applicationCategory: 'DeveloperApplication',
      operatingSystem: 'Web',
      browserRequirements: 'Requires JavaScript',
      offers: { '@type': 'Offer', price: '0', priceCurrency: 'USD' },
      image: OG_IMAGE,
    },
  ],
}).replace(/</g, '\\u003c')

/** Public landing shown to anonymous visitors when the deployment requires auth. */
export function Landing() {
  return (
    <div className="relative min-h-screen overflow-x-clip">
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: JSON_LD }} />
      <header className="sticky top-0 z-40 border-b border-white/[0.06] bg-[#060913]/80 backdrop-blur-xl">
        <div className="mx-auto flex h-14 max-w-6xl items-center gap-3 px-4 sm:px-6">
          <Link to="/" className="flex shrink-0 items-center gap-2.5 no-underline" aria-label="Starter home">
            <BrandMark />
            <span className="text-[15px] font-black tracking-tight text-white">Starter</span>
          </Link>
          <nav className="ml-auto flex items-center gap-2">
            <a href="#features" className="hidden rounded-lg px-2.5 py-1.5 text-[12px] font-semibold text-white/60 no-underline transition hover:bg-white/[0.06] hover:text-white sm:inline-block">
              What’s inside
            </a>
            <Link to="/login" className="btn btn-ghost px-3.5 py-2 text-[12.5px] no-underline">
              Sign in
            </Link>
          </nav>
        </div>
      </header>

      <main>
        <section className="relative mx-auto max-w-6xl px-4 pb-16 pt-16 sm:px-6 sm:pt-24">
          <div className="glow -top-24 left-1/4 h-80 w-80" style={{ background: 'rgba(99,102,241,0.3)' }} aria-hidden="true" />
          <div className="relative max-w-3xl">
            <div className="eyebrow">Agent-ready by default</div>
            <h1 className="gradient-text mt-3 text-4xl font-black leading-[1.05] tracking-tight sm:text-6xl">Ship your next agentic app on solid plumbing.</h1>
            <p className="mt-5 max-w-2xl text-[15px] leading-relaxed text-white/65">
              A clean, domain-agnostic foundation for full-stack apps with an AI agent: accounts and sessions, tenant-scoped storage, an admin console, first-party
              analytics, opt-in push reminders, a generic LangGraph agent on Atlas Agent Engine, and a deployable Docker stack.
            </p>
            <div className="mt-8 flex flex-wrap items-center gap-3">
              <Link to="/login" search={{ mode: 'register' }} className="btn btn-primary px-5 py-3 text-[13.5px] no-underline">
                Create your free account →
              </Link>
              <Link to="/login" className="btn btn-ghost px-5 py-3 text-[13.5px] no-underline">
                Sign in
              </Link>
            </div>
            <p className="mt-4 text-[11.5px] text-white/40">Every account gets its own private workspace. Export or delete your data at any time in Settings.</p>
          </div>
        </section>

        <section id="features" className="mx-auto max-w-6xl px-4 pb-20 sm:px-6">
          <div className="grid gap-4 sm:grid-cols-2">
            {FEATURES.map((f) => (
              <div key={f.title} className="glass card-hover rounded-2xl p-6">
                <h2 className="text-[15px] font-black tracking-tight text-white">{f.title}</h2>
                <p className="mt-2 text-[13px] leading-relaxed text-white/60">{f.body}</p>
              </div>
            ))}
          </div>
        </section>
      </main>

      <footer className="border-t border-white/[0.06]">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-x-4 gap-y-2 px-4 py-6 text-[12px] text-white/45 sm:px-6">
          <span>
            © {new Date().getFullYear()} {SITE_NAME}
          </span>
          <span className="ml-auto flex items-center gap-4">
            <Link to="/privacy" className="font-semibold text-white/60 no-underline hover:text-white">
              Privacy Policy
            </Link>
            <Link to="/terms" className="font-semibold text-white/60 no-underline hover:text-white">
              Terms of Service
            </Link>
          </span>
        </div>
      </footer>
    </div>
  )
}
