import { Link } from '@tanstack/react-router'
import { useEffect, type ReactNode } from 'react'
import { Brand } from './Brand'
import { MobileNav, type MobileMoreItem, type MobileNavItem } from './MobileNav'
import { api } from '~/lib/api'
import { signOut } from '~/lib/auth'
import { clearQueryCache, useQuery } from '~/lib/query'
import { clearToken } from '~/lib/token'

const linkCls =
  'rounded-lg px-1.5 py-1.5 text-[11.5px] font-semibold text-white/60 no-underline transition hover:bg-white/[0.06] hover:text-white sm:px-2.5 sm:text-[12px]'

export function TopBar({ children }: { children?: ReactNode }) {
  const { data: me } = useQuery('auth-me', api.authMe)

  // Invalid stored token → clear it; auth required but anonymous → go to /login.
  useEffect(() => {
    if (!me) return
    if (me.mode === 'invalid') {
      clearToken()
      clearQueryCache()
      return
    }
    if (me.required && !me.authenticated && typeof window !== 'undefined' && window.location.pathname !== '/login') {
      window.location.assign('/login')
    }
  }, [me])

  const primary: MobileNavItem[] = [
    { to: '/', label: 'Home', icon: 'home', exact: true },
    { to: '/agent', label: 'Agent', icon: 'sparkles' },
    { to: '/settings', label: 'Settings', icon: 'settings' },
  ]
  const more: MobileMoreItem[] = [
    ...(me?.isAdmin ? [{ to: '/admin', label: 'Admin', icon: 'shield' as const, hint: 'Owner-only operator console' }] : []),
  ]

  return (
    <>
    <header className="relative z-30 flex h-14 shrink-0 items-center gap-2 border-b border-white/[0.06] bg-[#060913]/70 px-3 backdrop-blur-xl sm:gap-3 sm:px-5">
      <Brand />
      <div className="no-scrollbar ml-auto hidden min-w-0 items-center gap-1 overflow-x-auto sm:gap-1.5 md:flex">
        {children}
        <Link to="/" className={linkCls}>
          Dashboard
        </Link>
        {/* scaffold:admin:start */}
        {me?.isAdmin && (
          <Link to="/admin" className={linkCls} title="Owner-only operator console">
            Admin
          </Link>
        )}
        {/* scaffold:admin:end */}
        <Link to="/settings" className={linkCls}>
          Settings
        </Link>
        {me?.authenticated ? (
          <button
            onClick={() => signOut(!!me.required)}
            className={`${linkCls} border-0 bg-transparent`}
            title={`${me.user?.email || 'Signed in'} — sign out`}
          >
            <span className="hidden items-center gap-1.5 sm:inline-flex">
              <span className="dot" style={{ background: '#34d399' }} />
              {me.user?.name || me.user?.email || 'signed in'}
            </span>
            <span className="font-bold text-rose-200/90 sm:ml-1.5">Sign out</span>
          </button>
        ) : (
          <Link to="/login" className={linkCls}>
            Sign in
          </Link>
        )}
      </div>
    </header>
    <MobileNav primary={primary} more={more} me={me} />
    </>
  )
}
