import * as React from 'react'
import { InlineError } from './InlineError'
import { api, type AgentProposal } from '~/lib/api'
import { bus } from '~/lib/bus'
import { formatApiError } from '~/lib/errors'
import { invalidateQueries, useQuery } from '~/lib/query'

/** Minimal proposal shape accepted by the shared cards (apps may pass richer rows). */
export type ProposalCardItem = {
  id: string
  kind: string
  title?: string
  summary?: string
  rationale?: string[] | string
  details?: string[]
  status?: string
  createdAt?: string | null
}

export type ProposalCardsProps<T extends ProposalCardItem = AgentProposal> = {
  queryKey?: string
  load?: () => Promise<T[]>
  approve?: (item: T) => Promise<unknown>
  reject?: (item: T) => Promise<unknown>
  onDecided?: () => void
  refreshKeys?: string[]
  emptyText?: string
  approveLabel?: string
  busyLabel?: string
  rejectLabel?: string
  renderDetails?: (proposal: T) => React.ReactNode
  noticeFor?: (proposal: T, approved: boolean) => string
}

/**
 * Approval-gated agent proposal cards (shared pattern).
 *
 * Loads pending proposals, lets the user approve (apply) or reject each one, and refreshes
 * affected queries + agent insights. Apps can override the loader/mutators for their own API
 * contract and render domain-specific preview details through `renderDetails`.
 */
export function ProposalCards<T extends ProposalCardItem = AgentProposal>({
  queryKey = 'proposals-pending',
  load,
  approve,
  reject,
  onDecided,
  refreshKeys = [],
  emptyText = 'No pending proposals. Run a workflow to get a suggestion from the agent.',
  approveLabel = 'Approve & apply',
  busyLabel = 'Applying…',
  rejectLabel = 'Reject',
  renderDetails,
  noticeFor,
}: ProposalCardsProps<T>) {
  const fetcher = load ?? (() => api.proposals('pending') as unknown as Promise<T[]>)
  const { data: proposals, error, reload } = useQuery<T[]>(queryKey, fetcher)
  const [busy, setBusy] = React.useState('')
  const [actionError, setActionError] = React.useState('')
  const [notice, setNotice] = React.useState('')

  const doApprove = approve ?? (async (item: T) => api.approveProposal(item.id))
  const doReject = reject ?? (async (item: T) => api.rejectProposal(item.id))

  const refresh = (proposal: T, approved: boolean) => {
    invalidateQueries('proposals')
    for (const key of refreshKeys) invalidateQueries(key)
    invalidateQueries('agent-insight')
    bus.emit('refresh', { insight: true })
    setNotice(noticeFor ? noticeFor(proposal, approved) : `${approved ? 'Approved' : 'Rejected'} “${proposal.title || proposal.kind}”.`)
    onDecided?.()
  }

  const decide = async (proposal: T, approved: boolean) => {
    setBusy(proposal.id)
    setActionError('')
    setNotice('')
    try {
      if (approved) await doApprove(proposal)
      else await doReject(proposal)
      refresh(proposal, approved)
    } catch (err) {
      setActionError(formatApiError(err))
    } finally {
      setBusy('')
    }
  }

  if (error) return <InlineError className="mt-3" message={`Couldn’t load agent proposals. ${formatApiError(error)}`} onRetry={reload} />
  const rows = proposals ?? []
  return (
    <div data-testid="proposal-cards">
      {actionError && (
        <p role="alert" className="mb-2 text-[11.5px] text-rose-300">
          {actionError}
        </p>
      )}
      {notice && <p className="mb-2 text-[11.5px] text-emerald-300">{notice}</p>}
      {!proposals && !error && <p className="text-[12px] text-white/45">Loading agent proposals…</p>}
      {proposals && rows.length === 0 && <p className="text-[12px] text-white/45">{emptyText}</p>}
      {rows.length > 0 && (
        <div className="space-y-3">
          {rows.map((p) => {
            const rationale = Array.isArray(p.rationale) ? p.rationale : p.rationale ? [p.rationale] : []
            return (
              <article key={p.id} className="glass-soft rounded-xl p-4" data-testid="proposal-card">
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div>
                    <div className="eyebrow">{p.kind.replaceAll('_', ' ')}</div>
                    <h3 className="mt-0.5 text-[14px] font-extrabold tracking-tight text-white">{p.title || p.kind.replaceAll('_', ' ')}</h3>
                  </div>
                  {p.status && <span className="pill">{p.status}</span>}
                </div>
                {p.summary && <p className="mt-1.5 text-[12px] leading-relaxed text-white/65">{p.summary}</p>}
                {rationale.length > 0 && (
                  <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[11.5px] text-white/55">
                    {rationale.map((reason) => (
                      <li key={reason}>{reason}</li>
                    ))}
                  </ul>
                )}
                {p.details && p.details.length > 0 && (
                  <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[11.5px] text-white/60">
                    {p.details.map((line) => (
                      <li key={line}>{line}</li>
                    ))}
                  </ul>
                )}
                {renderDetails?.(p)}
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <button type="button" disabled={busy === p.id} onClick={() => void decide(p, true)} className="btn btn-primary px-4 py-2 text-[12px]">
                    {busy === p.id ? busyLabel : approveLabel}
                  </button>
                  <button
                    type="button"
                    disabled={busy === p.id}
                    onClick={() => void decide(p, false)}
                    className="btn btn-ghost px-3 py-2 text-[12px] text-rose-300 hover:text-rose-200"
                  >
                    {rejectLabel}
                  </button>
                </div>
              </article>
            )
          })}
        </div>
      )}
    </div>
  )
}
