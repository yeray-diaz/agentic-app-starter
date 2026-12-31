import * as React from 'react'
import { AgentPanel } from './AgentPanel' // scaffold:agent
import { ProposalCards } from './ProposalCards' // scaffold:agent
import { InlineError } from './InlineError'
import { TopBar } from './TopBar'
import { api, type Item } from '~/lib/api'
import { track } from '~/lib/analytics' // scaffold:analytics
import { bus } from '~/lib/bus'
import { formatApiError } from '~/lib/errors'
import { invalidateQueries, useQuery } from '~/lib/query'

function todayIso(): string {
  const d = new Date()
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`
}

/**
 * Generic minimal dashboard shell: a stats row, an example CRUD resource (items) wired to the
 * API, and the agent panel. Replace `items` with your domain; keep the layout primitives.
 */
export function Dashboard() {
  const { data: items, error, reload } = useQuery<Item[]>('items', () => api.items())
  const [title, setTitle] = React.useState('')
  const [dueDate, setDueDate] = React.useState('')
  const [priority, setPriority] = React.useState('2')
  const [busy, setBusy] = React.useState(false)
  const [formError, setFormError] = React.useState('')
  const [rowError, setRowError] = React.useState('')
  // scaffold:agent:start
  const [reviewBusy, setReviewBusy] = React.useState(false)
  const [reviewError, setReviewError] = React.useState('')
  const [reviewNotice, setReviewNotice] = React.useState('')
  const [planGoal, setPlanGoal] = React.useState('')
  const [planBusy, setPlanBusy] = React.useState(false)
  // scaffold:agent:end

  const rows = items ?? []
  const today = todayIso()
  const open = rows.filter((i) => i.status !== 'done')
  const done = rows.filter((i) => i.status === 'done')
  const overdue = open.filter((i) => i.dueDate && i.dueDate < today)

  const refresh = () => {
    invalidateQueries('items')
    invalidateQueries('proposals') // scaffold:agent
    bus.emit('refresh', { insight: true })
  }

  // scaffold:agent:start
  const runWeeklyReview = async () => {
    setReviewBusy(true)
    setReviewError('')
    setReviewNotice('')
    try {
      const proposal = await api.runWeeklyReview()
      setReviewNotice(`Proposal ready: “${proposal.title}”. Review it below before applying.`)
      invalidateQueries('proposals')
    } catch (err) {
      setReviewError(formatApiError(err))
    } finally {
      setReviewBusy(false)
    }
  }

  const planItems = async (e: React.FormEvent) => {
    e.preventDefault()
    const goal = planGoal.trim()
    if (!goal) return
    setPlanBusy(true)
    setReviewError('')
    setReviewNotice('')
    try {
      const proposal = await api.planItems({ goal })
      setReviewNotice(`Proposal ready: “${proposal.title}”. Review it below before applying.`)
      setPlanGoal('')
      invalidateQueries('proposals')
    } catch (err) {
      setReviewError(formatApiError(err))
    } finally {
      setPlanBusy(false)
    }
  }
  // scaffold:agent:end

  const createItem = async (e: React.FormEvent) => {
    e.preventDefault()
    const trimmed = title.trim()
    if (!trimmed) return
    setBusy(true)
    setFormError('')
    try {
      await api.createItem({ title: trimmed, dueDate: dueDate || null, priority: Number(priority) })
      track('item_created') // scaffold:analytics
      setTitle('')
      setDueDate('')
      setPriority('2')
      refresh()
    } catch (err) {
      setFormError(formatApiError(err))
    } finally {
      setBusy(false)
    }
  }

  const toggle = async (item: Item) => {
    setRowError('')
    const next = item.status === 'done' ? 'open' : 'done'
    try {
      await api.updateItem(item.id, { status: next })
      if (next === 'done') track('item_completed') // scaffold:analytics
      refresh()
    } catch (err) {
      setRowError(formatApiError(err))
    }
  }

  const remove = async (item: Item) => {
    if (!window.confirm(`Delete “${item.title}”?`)) return
    setRowError('')
    try {
      await api.deleteItem(item.id)
      track('item_deleted') // scaffold:analytics
      refresh()
    } catch (err) {
      setRowError(formatApiError(err))
    }
  }

  return (
    <div className="app-page min-h-screen">
      <TopBar />
      <main className="relative mx-auto max-w-4xl px-4 py-8 sm:py-10">
        <div className="glow -top-16 right-0 h-64 w-64" style={{ background: 'rgba(99,102,241,0.25)' }} aria-hidden="true" />
        <div className="relative">
          <div className="eyebrow">Workspace</div>
          <h1 className="gradient-text mt-1 text-3xl font-black tracking-tight sm:text-4xl">Dashboard</h1>
          <p className="mt-2 max-w-2xl text-[13px] leading-relaxed text-white/60">
            This minimal dashboard shell exercises the whole plumbing — typed API client, tenant-scoped repository, domain events, analytics and the agent —
            with a tiny example resource called <b className="text-white/80">items</b>.
          </p>

          <section className="relative mt-6 grid grid-cols-3 gap-3" data-testid="item-stats">
            <Stat label="Open" value={open.length} tone="indigo" />
            <Stat label="Done" value={done.length} tone="emerald" />
            <Stat label="Overdue" value={overdue.length} tone="rose" />
          </section>

          <form onSubmit={createItem} className="glass relative mt-5 rounded-2xl p-5" data-testid="item-form">
            <div className="eyebrow">Add an item</div>
            <div className="mt-3 flex flex-wrap items-end gap-3">
              <label className="block min-w-[220px] flex-1">
                <span className="text-[12px] font-bold text-white/70">Title</span>
                <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="e.g. Review the launch checklist" maxLength={200} className="input mt-1.5" />
              </label>
              <label className="block">
                <span className="text-[12px] font-bold text-white/70">Due date</span>
                <input type="date" value={dueDate} onChange={(e) => setDueDate(e.target.value)} className="input mt-1.5" />
              </label>
              <label className="block">
                <span className="text-[12px] font-bold text-white/70">Priority</span>
                <select value={priority} onChange={(e) => setPriority(e.target.value)} className="input mt-1.5" aria-label="Priority">
                  <option value="1">High</option>
                  <option value="2">Normal</option>
                  <option value="3">Low</option>
                </select>
              </label>
              <button type="submit" disabled={busy || !title.trim()} className="btn btn-primary px-4 py-2 text-[12.5px]">
                {busy ? 'Adding…' : 'Add item'}
              </button>
            </div>
            {formError && (
              <p role="alert" className="mt-2 text-[11.5px] text-rose-300">
                {formError}
              </p>
            )}
          </form>

          <section className="glass relative mt-5 rounded-2xl p-5" data-testid="item-list">
            <div className="flex items-center justify-between gap-3">
              <div className="eyebrow">Items</div>
              <span className="text-[11px] text-white/40">
                {rows.length} total · {today}
              </span>
            </div>
            {error && <InlineError className="mt-3" message={`Couldn’t load items. ${formatApiError(error)}`} onRetry={reload} />}
            {rowError && (
              <p role="alert" className="mt-3 text-[11.5px] text-rose-300">
                {rowError}
              </p>
            )}
            {!items && !error && (
              <p role="status" className="mt-3 text-[12px] text-white/50">
                Loading items…
              </p>
            )}
            {items && rows.length === 0 && (
              <p className="mt-3 text-[12.5px] leading-relaxed text-white/50">
                Nothing here yet. Add an item above, or ask the agent below to create one for you.
              </p>
            )}
            {rows.length > 0 && (
              <ul className="mt-3 divide-y divide-white/[0.06]">
                {rows.map((item) => {
                  const isOverdue = item.status !== 'done' && !!item.dueDate && item.dueDate < today
                  return (
                    <li key={item.id} className="flex flex-wrap items-center gap-2.5 py-2.5">
                      <button
                        type="button"
                        onClick={() => void toggle(item)}
                        aria-label={item.status === 'done' ? `Reopen ${item.title}` : `Mark ${item.title} done`}
                        className={`flex h-5 w-5 shrink-0 items-center justify-center rounded-md border text-[11px] font-black transition ${
                          item.status === 'done' ? 'border-emerald-400/40 bg-emerald-500/20 text-emerald-200' : 'border-white/15 bg-white/[0.03] text-transparent hover:border-indigo-300/60'
                        }`}
                      >
                        ✓
                      </button>
                      <div className="min-w-0 flex-1">
                        <div className={`truncate text-[13px] font-semibold ${item.status === 'done' ? 'text-white/40 line-through' : 'text-white/85'}`}>{item.title}</div>
                        <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-[10.5px] text-white/40">
                          <span className="rounded border border-white/10 bg-white/[0.03] px-1.5 py-0.5 font-bold uppercase tracking-wide">
                            {item.priority === 1 ? 'High' : item.priority === 3 ? 'Low' : 'Normal'}
                          </span>
                          {item.dueDate && (
                            <span className={isOverdue ? 'font-bold text-rose-300' : ''}>
                              {isOverdue ? 'Overdue · ' : 'Due · '}
                              {item.dueDate}
                            </span>
                          )}
                        </div>
                      </div>
                      <button type="button" onClick={() => void remove(item)} className="btn btn-ghost btn-sm text-rose-300 hover:text-rose-200" aria-label={`Delete ${item.title}`}>
                        Delete
                      </button>
                    </li>
                  )
                })}
              </ul>
            )}
          </section>

          {/* scaffold:agent:start */}
          <section className="glass relative mt-5 rounded-2xl p-6" data-testid="agent-workflows">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <h2 className="eyebrow">Agent workflows</h2>
                <p className="mt-1.5 max-w-2xl text-[12.5px] leading-relaxed text-white/55">
                  Run a weekly review or ask the agent to plan concrete items. Changes stay pending until you approve the proposal.
                </p>
              </div>
              <button type="button" onClick={() => void runWeeklyReview()} disabled={reviewBusy} className="btn btn-ghost btn-sm">
                {reviewBusy ? 'Reviewing…' : 'Weekly review'}
              </button>
            </div>
            <form onSubmit={planItems} className="mt-3 flex flex-wrap items-end gap-2">
              <label className="block min-w-[220px] flex-1">
                <span className="text-[12px] font-bold text-white/70">Plan items with the agent</span>
                <input value={planGoal} onChange={(e) => setPlanGoal(e.target.value)} maxLength={240} placeholder="e.g. Prepare the launch week" className="input mt-1.5" />
              </label>
              <button type="submit" disabled={planBusy || !planGoal.trim()} className="btn btn-primary px-4 py-2 text-[12.5px]">
                {planBusy ? 'Planning…' : 'Plan items'}
              </button>
            </form>
            {reviewError && (
              <p role="alert" className="mt-2 text-[11.5px] text-rose-300">
                {reviewError}
              </p>
            )}
            {reviewNotice && <p className="mt-2 text-[11.5px] text-emerald-300">{reviewNotice}</p>}
            <div className="mt-4">
              <ProposalCards onDecided={refresh} refreshKeys={['items']} noticeFor={(p, approved) => `${approved ? 'Approved' : 'Rejected'} “${p.title}”.`} />
            </div>
          </section>
          <div className="hidden md:block">
            <AgentPanel />
          </div>
          {/* scaffold:agent:end */}
        </div>
      </main>
    </div>
  )
}

function Stat({ label, value, tone }: { label: string; value: number; tone: 'indigo' | 'emerald' | 'rose' }) {
  const tones: Record<string, string> = {
    indigo: 'from-indigo-500/20 to-transparent text-indigo-100',
    emerald: 'from-emerald-500/15 to-transparent text-emerald-100',
    rose: 'from-rose-500/15 to-transparent text-rose-100',
  }
  return (
    <div className={`glass relative overflow-hidden rounded-2xl p-4`}>
      <div className={`pointer-events-none absolute inset-0 bg-gradient-to-br ${tones[tone].split(' text-')[0]} opacity-60`} aria-hidden="true" />
      <div className="relative">
        <div className="eyebrow">{label}</div>
        <div className="mt-1 text-2xl font-black tabular tracking-tight text-white">{value}</div>
      </div>
    </div>
  )
}
