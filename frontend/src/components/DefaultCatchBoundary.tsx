import { ErrorComponent, Link, useLocation, useRouter } from '@tanstack/react-router'
import type { ErrorComponentProps } from '@tanstack/react-router'

export function DefaultCatchBoundary({ error }: ErrorComponentProps) {
  const router = useRouter()
  const isRoot = useLocation({ select: (location) => location.pathname === '/' })

  console.error('DefaultCatchBoundary Error:', error)

  return (
    <div className="flex min-h-[60vh] flex-1 flex-col items-center justify-center gap-6 p-6">
      <ErrorComponent error={error} />
      <div className="flex flex-wrap items-center justify-center gap-2">
        <button onClick={() => router.invalidate()} className="btn btn-primary px-3.5 py-2">
          Try again
        </button>
        <Link to="/" className="btn btn-ghost px-3.5 py-2 no-underline">
          {isRoot ? 'Home' : 'Go home'}
        </Link>
      </div>
    </div>
  )
}
