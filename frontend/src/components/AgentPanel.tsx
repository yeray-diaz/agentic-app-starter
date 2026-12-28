import * as React from 'react'
import { api, type AgentInsight, type AgentSummary } from '~/lib/api'
import { track } from '~/lib/analytics' // scaffold:analytics
import { formatApiError } from '~/lib/errors'
import { invalidateQueries, useQuery } from '~/lib/query'

/**
 * Generic agent panel: proactive insight card, structured-JSON summary task, chat (with tools,
 * sessions and memory on the server side) and a clear-conversation action. When Atlas Agent
 * Engine is not configured on the server it explains how to enable it instead of failing.
 */
export function AgentPanel() {
  const { data: status } = useQuery('agent-status', api.agentStatus)
  const configured = status?.mode === 'llm'

  const { data: insight, error: insightError } = useQuery<AgentInsight>(
    configured ? 'agent-insight:dashboard' : null,
    () => api.agentInsight('dashboard'),
    { staleMs: 120_000 },
  )
  const { data: history, error: historyError, reload: reloadHistory } = useQuery(configured ? 'agent-history' : null, api.agentHistory)

  const [input, setInput] = React.useState('')
  const [sending, setSending] = React.useState(false)
  const [error, setError] = React.useState('')
  const [summary, setSummary] = React.useState<AgentSummary | null>(null)
  const [summaryBusy, setSummaryBusy] = React.useState(false)
  const [summaryError, setSummaryError] = React.useState('')

  const sendMessage = async (text: string, insightContext?: string) => {
    const message = text.trim()
    if (!message || sending) return
    setSending(true)
    setError('')
    try {
      await api.agentChat(message, insightContext)
      track('agent_message_sent') // scaffold:analytics
      setInput('')
      reloadHistory()
      invalidateQueries('agent-insight')
    } catch (e) {
      setError(formatApiError(e))
    } finally {
      setSending(false)
    }
  }

  const summarize = async () => {
    setSummaryBusy(true)
    setSummaryError('')
    try {
      setSummary(await api.agentSummary())
    } catch (e) {
      setSummaryError(formatApiError(e))
    } finally {
      setSummaryBusy(false)
    }
  }

  const clearConversation = async () => {
    if (!window.confirm('Clear the agent conversation? The session starts fresh; long-term memories and workspace items are kept.')) return
    setError('')
    try {
      await api.agentClear()
      setSummary(null)
      reloadHistory()
      invalidateQueries('agent-insight')
    } catch (e) {
      setError(formatApiError(e))
    }
  }

  const messages = history ?? []

  return (
    <div className="glass relative mt-5 space-y-4 rounded-2xl p-6" data-testid="agent-panel">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="eyebrow">Agent</h2>
          <p className="mt-1.5 max-w-2xl text-[12.5px] leading-relaxed text-white/55">
            Your workspace assistant. It can read your items and create new ones through server-side tools, remembers your session and keeps a tool-call audit
            trail.
          </p>
        </div>
        <span className="pill shrink-0">{configured ? `LLM · ${status?.model ?? 'configured'}` : 'not configured'}</span>
      </div>

      {!configured ? (
        <p className="text-[12px] leading-relaxed text-white/55">
          The agent isn’t configured on this server yet. Deploy the Atlas Agent Engine workspace (see <code className="rounded bg-white/10 px-1">agent-engine/</code>)
          and set <code className="rounded bg-white/10 px-1">STARTER_AGENT_ENGINE_*</code> and <code className="rounded bg-white/10 px-1">STARTER_AGENT_TOOL_SECRET</code>{' '}
          on the backend. Everything else in the app works without it.
        </p>
      ) : (
        <>
          {/* proactive insight (structured JSON task) */}
          {insight ? (
            <div className="glass-soft rounded-xl p-4" data-testid="agent-insight">
              <div className="flex items-start gap-3">
                <span className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl bg-gradient-to-br from-indigo-500 to-fuchsia-500 text-[15px] text-white">✦</span>
                <div className="min-w-0 flex-1">
                  <div className="text-[13px] font-extrabold tracking-tight text-white">{insight.title}</div>
                  <p className="mt-1 text-[12px] leading-relaxed text-white/65">{insight.message}</p>
                  {insight.chips.length > 0 && (
                    <div className="mt-2.5 flex flex-wrap gap-1.5">
                      {insight.chips.map((chip) => (
                        <button
                          key={chip.label}
                          type="button"
                          disabled={sending}
                          onClick={() => void sendMessage(chip.prompt, `${insight.title}: ${insight.message}`)}
                          className="rounded-full border border-white/10 bg-white/[0.04] px-2.5 py-1 text-[11px] font-semibold text-white/70 transition hover:bg-white/[0.09] hover:text-white disabled:opacity-40"
                        >
                          {chip.label}
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              </div>
            </div>
          ) : insightError && !/503/.test(insightError) ? (
            <p role="alert" className="text-[11.5px] text-rose-300">
              Couldn’t load the insight. {formatApiError(insightError)}
            </p>
          ) : (
            <p role="status" className="text-[11.5px] text-white/45">
              {insightError ? 'Generating your first insight…' : 'Loading insight…'}
            </p>
          )}

          {/* structured JSON task: summary */}
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={summarize} disabled={summaryBusy} className="btn btn-ghost btn-sm">
              {summaryBusy ? 'Summarizing…' : 'Summarize workspace'}
            </button>
            <button type="button" onClick={() => void clearConversation()} className="btn btn-ghost btn-sm text-rose-300 hover:text-rose-200">
              Clear conversation
            </button>
            {summaryError && (
              <span role="alert" className="text-[11.5px] text-rose-300">
                {summaryError}
              </span>
            )}
          </div>
          {summary && (
            <div className="glass-soft rounded-xl p-4" data-testid="agent-summary">
              <div className="eyebrow">Workspace summary</div>
              <div className="mt-1.5 text-[13px] font-extrabold tracking-tight text-white">{summary.headline}</div>
              <p className="mt-1 text-[12px] leading-relaxed text-white/65">{summary.body}</p>
              {summary.highlights.length > 0 && (
                <ul className="mt-2 list-disc space-y-0.5 pl-5 text-[11.5px] text-white/55">
                  {summary.highlights.map((h) => (
                    <li key={h}>{h}</li>
                  ))}
                </ul>
              )}
            </div>
          )}

          {/* chat */}
          <div className="glass-soft max-h-80 space-y-2.5 overflow-y-auto rounded-xl p-4" data-testid="agent-history">
            {historyError ? (
              <p role="alert" className="text-[12px] text-rose-300">
                Couldn’t load the conversation. {formatApiError(historyError)}
              </p>
            ) : messages.length === 0 ? (
              <p className="text-[12px] text-white/45">No messages yet. Ask the agent what’s open, or tell it to add an item.</p>
            ) : (
              messages.map((m) => (
                <div key={m.id || `${m.ts}-${m.text.slice(0, 12)}`} className={m.role === 'user' ? 'flex justify-end' : 'flex justify-start'}>
                  <div
                    className={`max-w-[85%] whitespace-pre-wrap rounded-2xl px-3 py-2 text-[12.5px] leading-relaxed ${
                      m.role === 'user' ? 'bg-indigo-500/20 text-white' : 'border border-white/[0.07] bg-white/[0.04] text-white/80'
                    }`}
                  >
                    {m.text}
                  </div>
                </div>
              ))
            )}
            {sending && <p className="text-[11.5px] text-white/40">Thinking…</p>}
          </div>

          {error && (
            <p role="alert" className="text-[11.5px] text-rose-300">
              {error}
            </p>
          )}

          <form
            onSubmit={(e) => {
              e.preventDefault()
              void sendMessage(input)
            }}
            className="flex flex-wrap items-center gap-2"
          >
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask the agent, or say “add an item to review the PR tomorrow”"
              aria-label="Message the agent"
              maxLength={4000}
              className="input min-w-[200px] flex-1"
            />
            <button type="submit" disabled={sending || !input.trim()} className="btn btn-primary px-4 py-2 text-[12.5px]">
              {sending ? 'Sending…' : 'Send'}
            </button>
          </form>
        </>
      )}
    </div>
  )
}
