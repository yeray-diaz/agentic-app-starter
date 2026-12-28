import { Link } from '@tanstack/react-router'

export function NotFound({ children }: { children?: React.ReactNode }) {
  return (
    <div className="flex min-h-[60vh] flex-col items-center justify-center gap-4 p-6 text-center">
      <div>
        <div className="eyebrow">404</div>
        <p className="mt-2 text-[14px] text-white/70">{children || 'The page you are looking for does not exist.'}</p>
      </div>
      <div className="flex flex-wrap items-center justify-center gap-2">
        <button onClick={() => window.history.back()} className="btn btn-ghost px-3.5 py-2">
          Go back
        </button>
        <Link to="/" className="btn btn-primary px-3.5 py-2 no-underline">
          Start over
        </Link>
      </div>
    </div>
  )
}
