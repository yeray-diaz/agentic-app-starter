import * as React from 'react'
import { api, type AgentConversation, type AgentInsight, type AgentMessage, type AgentSummary } from '~/lib/api'
import { track } from '~/lib/analytics' // scaffold:analytics
import { formatApiError } from '~/lib/errors'
import { invalidateQueries, useQuery } from '~/lib/query'
import { createSmoothStream } from '~/lib/smoothStream'

function sortConversations(items: AgentConversation[]): AgentConversation[] {
  return [...items].sort((a, b) => String(b.updatedAt || b.createdAt || '').localeCompare(String(a.updatedAt || a.createdAt || '')))
}

function TypingDots() {
  return (
    <div className="chat-bubble-in flex items-start gap-2" aria-label="Agent is thinking">
      <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-500 to-fuchsia-500 text-[11px] text-white">✦</span>
      <div className="glass-soft flex items-center gap-1 rounded-2xl px-3.5 py-3">
        <span className="typing-dot h-1.5 w-1.5 rounded-full bg-white/60" />
        <span className="typing-dot h-1.5 w-1.5 rounded-full bg-white/60" style={{ animationDelay: '140ms' }} />
        <span className="typing-dot h-1.5 w-1.5 rounded-full bg-white/60" style={{ animationDelay: '280ms' }} />
      </div>
    </div>
  )
}

/**
 * Generic agent panel: proactive insight card, structured-JSON summary task, multi-conversation
 * chat (create / list / switch / close / delete) and smooth optimistic message rendering.
 * When Atlas Agent Engine is not configured on the server it explains how to enable it instead
 * of failing.
 */
export function AgentPanel() {
  const { data: status } = useQuery('agent-status', api.agentStatus)
  const configured = status?.mode === 'llm'

  const { data: insight, error: insightError } = useQuery<AgentInsight>(
    configured ? 'agent-insight:dashboard' : null,
    () => api.agentInsight('dashboard'),
    { staleMs: 120_000 },
  )

  const conversationsQ = useQuery(configured ? 'agent-conversations' : null, api.agentConversations)
  const [localConversations, setLocalConversations] = React.useState<AgentConversation[] | null>(null)
  const conversations = React.useMemo(
    () => sortConversations(localConversations ?? conversationsQ.data ?? []),
    [localConversations, conversationsQ.data],
  )

  React.useEffect(() => {
    if (conversationsQ.data !== undefined) setLocalConversations(sortConversations(conversationsQ.data))
  }, [conversationsQ.data])

  const [activeId, setActiveId] = React.useState<string | null>(null)
  const activeConversation = conversations.find((c) => c.id === activeId) ?? null
  const activeClosed = Boolean(activeConversation?.closed)

  const historyQ = useQuery(
    configured && activeId ? `agent-conversation:${activeId}` : null,
    async () => {
      const conversationId = activeId as string
      return { conversationId, messages: await api.agentConversationMessages(conversationId) }
    },
  )
  const historyMessages = historyQ.data && historyQ.data.conversationId === activeId ? historyQ.data.messages : undefined
  const historyLoading = Boolean(activeId) && historyMessages === undefined && !historyQ.error
  const [messages, setMessages] = React.useState<AgentMessage[]>([])
  React.useEffect(() => {
    const switched = syncedConversationRef.current !== activeId
    if (sendingConversationRef.current === activeId && !switched) return
    syncedConversationRef.current = activeId
    setMessages(historyMessages ?? [])
  }, [historyMessages, activeId])

  const [input, setInput] = React.useState('')
  const [sending, setSending] = React.useState(false)
  const [streamingReplyId, setStreamingReplyId] = React.useState<string | null>(null)
  const [error, setError] = React.useState('')
  const [summary, setSummary] = React.useState<AgentSummary | null>(null)
  const [summaryBusy, setSummaryBusy] = React.useState(false)
  const [summaryError, setSummaryError] = React.useState('')
  const [listOpen, setListOpen] = React.useState(false)
  const [convBusy, setConvBusy] = React.useState(false)
  const autoCreateRef = React.useRef(false)
  const activeIdRef = React.useRef<string | null>(activeId)
  activeIdRef.current = activeId
  const sendingConversationRef = React.useRef<string | null>(null)
  const syncedConversationRef = React.useRef<string | null>(null)
  const historyRef = React.useRef<HTMLDivElement>(null)
  const scrollInitializedRef = React.useRef<string | null>(null)

  const scrollToEnd = React.useCallback((smooth: boolean) => {
    const el = historyRef.current
    if (!el) return
    const reduce = typeof window !== 'undefined' && typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const behavior: ScrollBehavior = smooth && !reduce ? 'smooth' : 'auto'
    if (typeof el.scrollTo === 'function') el.scrollTo({ top: el.scrollHeight, behavior })
    else el.scrollTop = el.scrollHeight
  }, [])

  // Jump straight to the end when opening/switching a conversation; animate smooth on new turns.
  React.useLayoutEffect(() => {
    if (!activeId || historyLoading) return
    const firstForConversation = scrollInitializedRef.current !== activeId
    if (firstForConversation) scrollInitializedRef.current = activeId
    scrollToEnd(!firstForConversation)
  }, [activeId, historyLoading, messages, sending, scrollToEnd])

  const reloadConversations = conversationsQ.reload
  const createConversation = React.useCallback(async () => {
    setConvBusy(true)
    setError('')
    try {
      const conv = await api.agentCreateConversation()
      setLocalConversations((prev) => sortConversations([conv, ...(prev ?? []).filter((c) => c.id !== conv.id)]))
      setActiveId(conv.id)
      setMessages([])
      setSummary(null)
      setListOpen(false)
      reloadConversations()
      return conv
    } catch (e) {
      setError(formatApiError(e))
      return null
    } finally {
      setConvBusy(false)
    }
  }, [reloadConversations])

  // Select the newest open conversation on first load; create one automatically when none exist.
  const conversationsLoaded = conversationsQ.data !== undefined || localConversations !== null
  React.useEffect(() => {
    if (!configured || !conversationsLoaded) return
    if (conversations.length === 0) {
      if (autoCreateRef.current) return
      autoCreateRef.current = true
      void createConversation().finally(() => {
        autoCreateRef.current = false
      })
      return
    }
    if (!activeId || !conversations.some((c) => c.id === activeId)) {
      const open = conversations.find((c) => !c.closed) ?? conversations[0]
      if (open) setActiveId(open.id)
    }
  }, [configured, conversationsLoaded, conversations, activeId, createConversation])

  const sendMessage = async (text: string, insightContext?: string) => {
    const message = text.trim()
    if (!message || sending || !activeId || activeClosed) return
    const targetConversationId = activeId
    const tempId = `local-${Date.now()}`
    const replyId = `local-reply-${Date.now()}`
    const optimistic: AgentMessage = { id: tempId, role: 'user', text: message, ts: new Date().toISOString() }
    setMessages((m) => [...m, optimistic])
    setInput('')
    setError('')
    sendingConversationRef.current = targetConversationId
    setSending(true)
    setStreamingReplyId(null)
    let displayed = false
    const stream = createSmoothStream(
      (piece, first) => {
        if (activeIdRef.current !== targetConversationId) return
        if (first) {
          displayed = true
          setStreamingReplyId(replyId)
          setMessages((m) => [...m, { id: replyId, role: 'assistant', text: piece, ts: new Date().toISOString() }])
        } else {
          setMessages((m) => m.map((item) => (item.id === replyId ? { ...item, text: `${item.text}${piece}` } : item)))
        }
      },
      () => activeIdRef.current === targetConversationId,
    )
    try {
      const res = await api.agentChatStream(message, insightContext, targetConversationId, stream.push)
      await stream.finish()
      track('agent_message_sent') // scaffold:analytics
      if (activeIdRef.current === targetConversationId) {
        if (displayed) {
          setMessages((m) => m.map((item) => (item.id === replyId ? { ...item, text: res.reply } : item)))
        } else {
          setMessages((m) => [...m, { id: replyId, role: 'assistant', text: res.reply, ts: new Date().toISOString() }])
        }
      }
      invalidateQueries(`agent-conversation:${targetConversationId}`)
      reloadConversations()
      invalidateQueries('agent-insight')
    } catch (e) {
      stream.cancel()
      setError(formatApiError(e))
      if (activeIdRef.current === targetConversationId) {
        setMessages((m) => m.filter((item) => item.id !== tempId && item.id !== replyId))
      }
      invalidateQueries(`agent-conversation:${targetConversationId}`)
    } finally {
      stream.cancel()
      if (sendingConversationRef.current === targetConversationId) sendingConversationRef.current = null
      setSending(false)
      setStreamingReplyId(null)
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

  const closeConversation = async () => {
    if (!activeId || activeClosed || convBusy) return
    setConvBusy(true)
    setError('')
    try {
      const closed = await api.agentCloseConversation(activeId)
      const remaining = conversations.filter((c) => c.id !== activeId)
      setLocalConversations(sortConversations([closed, ...remaining]))
      const next = remaining.find((c) => !c.closed) ?? remaining[0] ?? null
      if (next) setActiveId(next.id)
      else setActiveId(null)
      reloadConversations()
      if (!next) {
        const conv = await api.agentCreateConversation()
        setLocalConversations((prev) => sortConversations([conv, ...(prev ?? []).filter((c) => c.id !== conv.id)]))
        setActiveId(conv.id)
        reloadConversations()
      }
    } catch (e) {
      setError(formatApiError(e))
    } finally {
      setConvBusy(false)
    }
  }

  const deleteConversation = async (id: string) => {
    if (convBusy) return
    if (!window.confirm('Delete this conversation? Its messages will be permanently removed.')) return
    setConvBusy(true)
    setError('')
    try {
      await api.agentDeleteConversation(id)
      const remaining = conversations.filter((c) => c.id !== id)
      setLocalConversations(sortConversations(remaining))
      if (id === activeId) {
        const next = remaining.find((c) => !c.closed) ?? remaining[0] ?? null
        setActiveId(next?.id ?? null)
        if (!next) {
          const conv = await api.agentCreateConversation()
          setLocalConversations((prev) => sortConversations([conv, ...(prev ?? []).filter((c) => c.id !== conv.id)]))
          setActiveId(conv.id)
        }
      }
      reloadConversations()
    } catch (e) {
      setError(formatApiError(e))
    } finally {
      setConvBusy(false)
    }
  }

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
                          disabled={sending || activeClosed || !activeId}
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

          {/* conversation switcher + create / close / delete */}
          <div className="space-y-2" data-testid="agent-conversations">
            <div className="flex flex-wrap items-center gap-1.5">
              <div className="relative min-w-0 flex-1">
                <button
                  type="button"
                  onClick={() => setListOpen((o) => !o)}
                  aria-expanded={listOpen}
                  aria-label="Conversations"
                  disabled={!conversationsLoaded}
                  className="input flex w-full items-center gap-2 text-left text-[12px] disabled:opacity-50"
                >
                  <span className="min-w-0 flex-1 truncate">{activeConversation?.title ?? 'No conversations yet'}</span>
                  {activeClosed && <span className="pill shrink-0 text-[10px]">closed</span>}
                  <span className="shrink-0 text-white/40">▾</span>
                </button>
                {listOpen && (
                  <div
                    className="absolute z-20 mt-1 max-h-64 w-full overflow-y-auto rounded-xl border border-white/10 bg-[#0b1020] p-1 shadow-2xl"
                    data-testid="agent-conversation-list"
                  >
                    {conversations.length === 0 ? (
                      <p className="px-2 py-2 text-[11.5px] text-white/45">No conversations yet.</p>
                    ) : (
                      conversations.map((conv) => (
                        <div
                          key={conv.id}
                          className={`flex items-center gap-1 rounded-lg px-2 py-1.5 ${conv.id === activeId ? 'bg-indigo-500/20' : 'hover:bg-white/[0.05]'}`}
                        >
                          <button
                            type="button"
                            onClick={() => {
                              setActiveId(conv.id)
                              setListOpen(false)
                              setSummary(null)
                            }}
                            className="min-w-0 flex-1 text-left"
                          >
                            <span className="block truncate text-[12px] font-semibold text-white/85">{conv.title}</span>
                            <span className="block truncate text-[10.5px] text-white/40">
                              {conv.closed ? 'Closed' : `${conv.messageCount ?? 0} messages`}
                              {conv.preview ? ` · ${conv.preview}` : ''}
                            </span>
                          </button>
                          <button
                            type="button"
                            onClick={() => void deleteConversation(conv.id)}
                            aria-label={`Delete conversation ${conv.title}`}
                            title="Delete conversation"
                            className="rounded p-1 text-[11px] text-rose-300 transition hover:bg-white/10"
                          >
                            ✕
                          </button>
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>
              <button type="button" onClick={() => void createConversation()} disabled={convBusy} className="btn btn-ghost btn-sm">
                New
              </button>
              <button
                type="button"
                onClick={() => void closeConversation()}
                disabled={convBusy || !activeConversation || activeClosed}
                className="btn btn-ghost btn-sm"
              >
                Close
              </button>
              <button
                type="button"
                onClick={() => activeId && void deleteConversation(activeId)}
                disabled={convBusy || !activeId}
                className="btn btn-ghost btn-sm text-rose-300 hover:text-rose-200"
              >
                Delete
              </button>
            </div>
            {conversationsQ.error && (
              <p role="alert" className="text-[11.5px] text-rose-300">
                Couldn’t load conversations. {formatApiError(conversationsQ.error)}
              </p>
            )}
            {activeClosed && (
              <p className="text-[11.5px] text-white/50">
                This conversation is closed and read-only. Start a new conversation to keep chatting.
              </p>
            )}
          </div>

          {/* chat */}
          <div ref={historyRef} className="glass-soft max-h-80 space-y-2.5 overflow-y-auto rounded-xl p-4" data-testid="agent-history">
            {historyQ.error ? (
              <p role="alert" className="text-[12px] text-rose-300">
                Couldn’t load the conversation. {formatApiError(historyQ.error)}
              </p>
            ) : historyLoading && messages.length === 0 ? (
              <p className="text-[12px] text-white/45">Loading conversation…</p>
            ) : messages.length === 0 ? (
              <p className="text-[12px] text-white/45">No messages yet. Ask the agent what’s open, or tell it to add an item.</p>
            ) : (
              messages.map((m, index) => (
                <div
                  key={`${index}-${m.role}`}
                  className={`chat-bubble-in flex ${m.role === 'user' ? 'justify-end' : 'justify-start'}`}
                >
                  <div
                    className={`max-w-[85%] whitespace-pre-wrap rounded-2xl px-3 py-2 text-[12.5px] leading-relaxed ${
                      m.role === 'user' ? 'bg-indigo-500/20 text-white' : 'border border-white/[0.07] bg-white/[0.04] text-white/80'
                    }`}
                  >
                    {m.text}
                    {m.id === streamingReplyId && (
                      <span className="stream-caret" aria-hidden="true">
                        ▍
                      </span>
                    )}
                  </div>
                </div>
              ))
            )}
            {sending && !streamingReplyId && <TypingDots />}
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
              placeholder={activeClosed ? 'This conversation is closed' : 'Ask the agent, or say “add an item to review the PR tomorrow”'}
              aria-label="Message the agent"
              maxLength={4000}
              disabled={activeClosed || !activeId}
              className="input min-w-[200px] flex-1 disabled:opacity-50"
            />
            <button type="submit" disabled={sending || activeClosed || !activeId || !input.trim()} className="btn btn-primary px-4 py-2 text-[12.5px]">
              {sending ? 'Sending…' : 'Send'}
            </button>
          </form>
        </>
      )}
    </div>
  )
}
