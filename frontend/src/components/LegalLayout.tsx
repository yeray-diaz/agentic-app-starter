import { Link } from '@tanstack/react-router'
import type { ReactNode } from 'react'
import { LEGAL_CONTACT_EMAIL, LEGAL_EFFECTIVE_DATE, LEGAL_ENTITY, LEGAL_JURISDICTION, LEGAL_SITE } from '~/lib/legal'
import { BrandMark } from '~/components/Brand'

export function LegalLayout({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="min-h-screen">
      <header className="flex h-14 items-center justify-between px-4 sm:px-6">
        <Link to="/" className="flex items-center gap-2.5 no-underline" aria-label="Starter home">
          <BrandMark />
          <span className="text-[15px] font-black tracking-tight text-white">Starter</span>
        </Link>
        <Link to="/login" className="text-[12px] font-semibold text-white/55 no-underline transition hover:text-white">
          Sign in →
        </Link>
      </header>

      <main className="relative mx-auto max-w-3xl px-4 pb-20 pt-5 sm:px-6">
        <div className="glow -top-20 left-1/4 h-72 w-72" style={{ background: 'rgba(99,102,241,0.22)' }} aria-hidden="true" />
        <div className="eyebrow relative">Legal</div>
        <h1 className="gradient-text relative mt-1 text-4xl font-black leading-tight tracking-tight">{title}</h1>
        <p className="relative mt-2 text-[12px] text-white/45">
          Effective {LEGAL_EFFECTIVE_DATE} · {LEGAL_ENTITY} · {LEGAL_JURISDICTION} · {LEGAL_SITE}
        </p>

        <div className="relative mt-8 space-y-7 text-[13.5px] leading-relaxed text-white/70">{children}</div>

        <footer className="relative mt-12 flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-white/[0.07] pt-5 text-[12px] text-white/45">
          <Link to="/privacy" className="font-semibold text-white/60 no-underline hover:text-white">
            Privacy Policy
          </Link>
          <span aria-hidden="true">·</span>
          <Link to="/terms" className="font-semibold text-white/60 no-underline hover:text-white">
            Terms of Service
          </Link>
          <span aria-hidden="true">·</span>
          <a href={`mailto:${LEGAL_CONTACT_EMAIL}`} className="font-semibold text-white/60 no-underline hover:text-white">
            Contact
          </a>
          <span className="ml-auto">
            © {new Date().getFullYear()} {LEGAL_ENTITY}
          </span>
        </footer>
      </main>
    </div>
  )
}

export function LegalSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section>
      <h2 className="text-[15px] font-extrabold tracking-tight text-white">{title}</h2>
      <div className="mt-2 space-y-2.5">{children}</div>
    </section>
  )
}

export function LegalList({ items }: { items: string[] }) {
  return (
    <ul className="list-disc space-y-1.5 pl-5 marker:text-indigo-300/70">
      {items.map((item) => (
        <li key={item}>{item}</li>
      ))}
    </ul>
  )
}
