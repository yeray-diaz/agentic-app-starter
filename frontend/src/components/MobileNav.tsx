import { Link, useRouterState } from '@tanstack/react-router'
import * as React from 'react'
import { createPortal } from 'react-dom'
import { signOut } from '~/lib/auth'

export type MobileNavIcon =
  | 'home'
  | 'timeline'
  | 'sparkles'
  | 'wallet'
  | 'target'
  | 'book'
  | 'activity'
  | 'chart'
  | 'list'
  | 'shield'
  | 'settings'
  | 'cards'
  | 'practice'
  | 'stories'
  | 'trophy'
  | 'progress'
  | 'plan'
  | 'history'
  | 'dumbbell'
  | 'program'
  | 'review'
  | 'more'
  | 'plus'
  | 'goal'
  | 'habit'

export type MobileNavItem = {
  to: string
  label: string
  icon: MobileNavIcon
  match?: string[]
  exact?: boolean
}

export type MobileMoreItem = {
  to?: string
  label: string
  icon?: MobileNavIcon
  hint?: string
  danger?: boolean
  exact?: boolean
  match?: string[]
  onClick?: () => void
}

type NavMe = {
  authenticated?: boolean
  required?: boolean
  isAdmin?: boolean
  user?: { email?: string; name?: string } | null
} | null | undefined

const ICONS: Record<MobileNavIcon, React.ReactNode> = {
  home: (
    <>
      <path d="M3 10.5 12 3l9 7.5" />
      <path d="M5 9.5V21h14V9.5" />
    </>
  ),
  timeline: <path d="M3 12h4l2.5-7 4 14 2.5-7H21" />,
  sparkles: (
    <>
      <path d="M12 3l1.7 4.8L18.5 9.5l-4.8 1.7L12 16l-1.7-4.8L5.5 9.5l4.8-1.7L12 3Z" />
      <path d="M19 15l.7 2.1 2.1.7-2.1.7L19 21l-.7-2.5-2.1-.7 2.1-.7L19 15Z" />
    </>
  ),
  wallet: (
    <>
      <path d="M3 7h18v13H3z" />
      <path d="M3 7l2-3h14l2 3M16 13h2" />
    </>
  ),
  target: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <circle cx="12" cy="12" r="4" />
      <circle cx="12" cy="12" r="0.6" />
    </>
  ),
  book: (
    <>
      <path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v16H6.5A2.5 2.5 0 0 0 4 21.5v-16Z" />
      <path d="M4 19a2.5 2.5 0 0 1 2.5-2.5H20" />
    </>
  ),
  activity: <path d="M3 12h4l2.5-7 4 14 2.5-7H21" />,
  chart: (
    <>
      <path d="M4 20V10M10 20V4M16 20v-7M22 20H2" />
    </>
  ),
  list: (
    <>
      <path d="M8 6h13M8 12h13M8 18h13" />
      <path d="M3.5 6h.01M3.5 12h.01M3.5 18h.01" />
    </>
  ),
  shield: <path d="M12 3 4 6v6c0 4.5 3.2 7.8 8 9 4.8-1.2 8-4.5 8-9V6l-8-3Z" />,
  settings: (
    <>
      <circle cx="12" cy="12" r="3" />
      <path d="M19 12a7 7 0 0 0-.1-1.2l2-1.5-2-3.4-2.3 1a7 7 0 0 0-2-1.2L14.2 3h-4.4l-.4 2.7a7 7 0 0 0-2 1.2l-2.3-1-2 3.4 2 1.5A7 7 0 0 0 5 12c0 .4 0 .8.1 1.2l-2 1.5 2 3.4 2.3-1a7 7 0 0 0 2 1.2l.4 2.7h4.4l.4-2.7a7 7 0 0 0 2-1.2l2.3 1 2-3.4-2-1.5c.1-.4.1-.8.1-1.2Z" />
    </>
  ),
  cards: (
    <>
      <rect x="4" y="7" width="16" height="12" rx="1.5" />
      <path d="M7 4h13v3" />
    </>
  ),
  practice: <path d="M9 18l-6-6 6-6M15 6l6 6-6 6" />,
  stories: (
    <>
      <rect x="4" y="5" width="16" height="14" rx="1.5" />
      <path d="M8 9h8M8 13h6" />
    </>
  ),
  trophy: (
    <>
      <path d="M8 21h8M12 17v4" />
      <path d="M7 4h10v5a5 5 0 0 1-10 0V4Z" />
      <path d="M7 6H4v2a3 3 0 0 0 3 3M17 6h3v2a3 3 0 0 1-3 3" />
    </>
  ),
  progress: <path d="M4 19V5M4 19h16M8 15l3-4 3 2 5-6" />,
  plan: (
    <>
      <rect x="4" y="5" width="16" height="15" rx="1.5" />
      <path d="M8 3v4M16 3v4M4 10h16" />
    </>
  ),
  history: <path d="M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5M12 7v5l3 2" />,
  dumbbell: <path d="M6 7v10M3 9v6M18 7v10M21 9v6M6 12h12" />,
  program: (
    <>
      <rect x="4" y="6" width="16" height="12" rx="1.5" />
      <path d="M4 10h16M9 10v8" />
    </>
  ),
  review: (
    <>
      <circle cx="12" cy="12" r="9" />
      <path d="M8 12l2.5 2.5L16 9" />
    </>
  ),
  more: (
    <>
      <circle cx="5" cy="12" r="1.2" />
      <circle cx="12" cy="12" r="1.2" />
      <circle cx="19" cy="12" r="1.2" />
    </>
  ),
  plus: <path d="M12 5v14M5 12h14" />,
  goal: (
    <>
      <circle cx="12" cy="12" r="8.5" />
      <circle cx="12" cy="12" r="4" />
    </>
  ),
  habit: <path d="M4 12a8 8 0 1 1 2.3 5.7M4 12V7M4 12h5" />,
}

function NavIcon({ name, className = 'h-[19px] w-[19px]' }: { name: MobileNavIcon; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" className={className} aria-hidden="true">
      {ICONS[name]}
    </svg>
  )
}

/**
 * Mobile bottom navigation shown below 768px. Primary destinations stay in the bar; the rest are
 * grouped into the More sheet so the bar never overflows on narrow phones.
 */
export function MobileNav({ primary, more = [], me }: { primary: MobileNavItem[]; more?: MobileMoreItem[]; me?: NavMe }) {
  const pathname = useRouterState({ select: (s) => s.location.pathname })
  const [open, setOpen] = React.useState(false)

  React.useEffect(() => {
    setOpen(false)
  }, [pathname])

  React.useEffect(() => {
    if (!open) return
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && setOpen(false)
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [open])

  const isActive = (item: Pick<MobileNavItem, 'to' | 'match' | 'exact'>) => {
    const targets = item.match ?? [item.to]
    return targets.some((target) => {
      if (item.exact || target === '/') return pathname === target
      return pathname === target || pathname.startsWith(`${target}/`)
    })
  }
  const primaryActive = primary.some((item) => isActive(item))
  const moreActive = !primaryActive && more.some((item) => item.to && isActive({ to: item.to, exact: item.exact, match: item.match }))

  return (
    <>
      <nav
        data-testid="mobile-nav"
        aria-label="Primary mobile navigation"
        className="fixed inset-x-0 bottom-0 z-50 border-t border-white/[0.08] bg-[#070b16]/95 pb-[calc(0.35rem+env(safe-area-inset-bottom,0px))] pt-1 shadow-[0_-16px_40px_-24px_rgba(0,0,0,0.9)] backdrop-blur-xl md:hidden"
      >
        <div className="mx-auto flex max-w-lg items-stretch justify-around">
          {primary.map((item) => {
            const active = isActive(item)
            return (
              <Link
                key={item.to}
                to={item.to}
                aria-current={active ? 'page' : undefined}
                className={`flex min-w-0 flex-1 flex-col items-center gap-0.5 rounded-xl px-1 py-1.5 text-[10px] font-semibold no-underline transition ${
                  active ? 'text-white' : 'text-white/50 hover:text-white/80'
                }`}
              >
                <span className={`flex h-7 w-12 items-center justify-center rounded-xl transition ${active ? 'bg-indigo-500/20 text-indigo-200' : 'text-white/55'}`}>
                  <NavIcon name={item.icon} />
                </span>
                <span className="max-w-full truncate">{item.label}</span>
              </Link>
            )
          })}
          <button
            type="button"
            onClick={() => setOpen(true)}
            aria-label="More navigation"
            aria-haspopup="dialog"
            aria-expanded={open}
            className={`flex min-w-0 flex-1 flex-col items-center gap-0.5 rounded-xl px-1 py-1.5 text-[10px] font-semibold transition ${
              moreActive || open ? 'text-white' : 'text-white/50 hover:text-white/80'
            }`}
          >
            <span className={`flex h-7 w-12 items-center justify-center rounded-xl transition ${moreActive || open ? 'bg-indigo-500/20 text-indigo-200' : 'text-white/55'}`}>
              <NavIcon name="more" />
            </span>
            <span className="max-w-full truncate">More</span>
          </button>
        </div>
      </nav>

      {open &&
        typeof document !== 'undefined' &&
        createPortal(
          <>
            <div className="fixed inset-0 z-[60] bg-black/50 backdrop-blur-sm md:hidden" onClick={() => setOpen(false)} />
            <div
              role="dialog"
              aria-modal="true"
              aria-label="More navigation"
              data-testid="mobile-more-sheet"
              className="fixed inset-x-2 bottom-[calc(4.35rem+env(safe-area-inset-bottom,0px))] z-[70] max-h-[70vh] overflow-y-auto rounded-2xl border border-white/10 bg-[#0b1020]/98 p-2 shadow-[0_24px_70px_-18px_rgba(0,0,0,0.95)] md:hidden"
            >
              {more.length > 0 && <div className="px-2 pb-1 pt-1 text-[9.5px] font-extrabold uppercase tracking-[0.14em] text-white/35">More</div>}
              {more.map((item) => {
                const active = Boolean(item.to && !primaryActive && isActive({ to: item.to, exact: item.exact, match: item.match }))
                const inner = (
                  <>
                    {item.icon && (
                      <span className={`flex h-8 w-8 shrink-0 items-center justify-center rounded-lg ${item.danger ? 'bg-rose-500/10 text-rose-300' : 'bg-white/[0.05] text-white/70'}`}>
                        <NavIcon name={item.icon} className="h-[17px] w-[17px]" />
                      </span>
                    )}
                    <span className="min-w-0 flex-1">
                      <span className={`block truncate text-[12.5px] font-semibold ${item.danger ? 'text-rose-300' : active ? 'text-white' : 'text-white/80'}`}>{item.label}</span>
                      {item.hint && <span className="block truncate text-[10.5px] text-white/40">{item.hint}</span>}
                    </span>
                    <span aria-hidden="true" className="shrink-0 text-white/30">
                      →
                    </span>
                  </>
                )
                const cls = `flex w-full items-center gap-2.5 rounded-xl px-2 py-2 text-left no-underline transition hover:bg-white/[0.06] ${active ? 'bg-indigo-500/15' : ''}`
                return item.to ? (
                  <Link key={item.to} to={item.to} onClick={() => setOpen(false)} className={cls}>
                    {inner}
                  </Link>
                ) : (
                  <button
                    key={item.label}
                    type="button"
                    onClick={() => {
                      setOpen(false)
                      item.onClick?.()
                    }}
                    className={cls}
                  >
                    {inner}
                  </button>
                )
              })}
              <div className="my-1.5 border-t border-white/[0.07]" />
              {me?.authenticated ? (
                <div className="flex items-center gap-2 rounded-xl px-2 py-1.5">
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-[11.5px] font-semibold text-white/80">{me.user?.name || me.user?.email || 'Signed in'}</div>
                    {me.user?.email && me.user?.name && <div className="truncate text-[10px] text-white/40">{me.user.email}</div>}
                  </div>
                  <button
                    type="button"
                    onClick={() => {
                      setOpen(false)
                      signOut(!!me.required)
                    }}
                    className="rounded-lg border border-rose-300/20 bg-rose-500/10 px-2.5 py-1.5 text-[11px] font-bold text-rose-200 transition hover:bg-rose-500/20"
                  >
                    Sign out
                  </button>
                </div>
              ) : (
                <Link to="/login" onClick={() => setOpen(false)} className="flex items-center justify-between rounded-xl px-2 py-2 text-[12px] font-semibold text-white/80 no-underline transition hover:bg-white/[0.06]">
                  Sign in <span aria-hidden="true">→</span>
                </Link>
              )}
            </div>
          </>,
          document.body,
        )}
    </>
  )
}
