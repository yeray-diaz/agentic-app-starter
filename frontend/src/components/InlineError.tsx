/** Visible, recoverable error surface for data-loading failures. */
export function InlineError({
  message,
  onRetry,
  className = '',
}: {
  message: string
  onRetry?: () => void
  className?: string
}) {
  return (
    <div role="alert" className={`flex flex-wrap items-center gap-3 rounded-xl border border-rose-400/20 bg-rose-500/[0.08] px-3.5 py-2.5 text-[12px] leading-relaxed text-rose-200 ${className}`}>
      <span className="min-w-0 flex-1">{message}</span>
      {onRetry && (
        <button type="button" onClick={onRetry} className="shrink-0 rounded-lg border border-rose-300/25 bg-rose-400/10 px-2.5 py-1 text-[11px] font-bold text-rose-100 transition hover:bg-rose-400/20">
          Retry
        </button>
      )}
    </div>
  )
}
