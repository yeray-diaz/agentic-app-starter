import type { ZodType } from 'zod'
import { createIsomorphicFn } from '@tanstack/react-start'
import {
  AgentChatSchema,
  AgentConversationSchema, // scaffold:agent
  AgentHistorySchema, // scaffold:agent
  AgentInsightSchema, // scaffold:agent
  AgentProposalSchema, // scaffold:agent
  AgentSnapshotSchema, // scaffold:agent
  AgentStatusSchema, // scaffold:agent
  AgentSummarySchema, // scaffold:agent
  AuthMeSchema,
  AuthSessionSchema,
  CalendarConnectSchema, // scaffold:calendar
  CalendarStatusSchema, // scaffold:calendar
  EmailPrefsSchema,
  ItemSchema,
  OAuthProvidersSchema, // scaffold:oauth
  OkSchema,
  PasswordChangedSchema,
  PushPrefsSchema, // scaffold:push
  PushSubscriptionsOutSchema, // scaffold:push
  PushTestOutSchema, // scaffold:push
  SettingsSchema,
} from './schemas'

const BASE = ''

/**
 * Isomorphic fetch: during SSR the loader forwards the incoming Cookie header to the internal
 * FastAPI service; in the browser it uses the same-origin `/api` proxy with cookies included.
 */
const transportFetch = createIsomorphicFn()
  .server(async (path: string, init?: RequestInit): Promise<Response> => {
    const { getRequestHeader } = await import('@tanstack/react-start/server')
    const cookie = getRequestHeader('cookie')
    const base = (process.env.STARTER_API_INTERNAL_URL || process.env.STARTER_API || 'http://127.0.0.1:8000').replace(/\/$/, '')
    const headers = new Headers(init?.headers || {})
    if (cookie) headers.set('cookie', cookie)
    return fetch(base + path, { ...init, headers })
  })
  .client((path: string, init?: RequestInit): Promise<Response> => fetch(path, { ...init, credentials: 'include' }))

async function errorDetail(res: Response): Promise<string> {
  const text = await res.text()
  let detail = text
  try {
    const j = JSON.parse(text)
    if (typeof j.detail === 'string') detail = j.detail
    else if (Array.isArray(j.detail) && j.detail[0]?.msg) detail = `${j.detail[0].loc?.slice(-1)?.[0] ?? ''}: ${j.detail[0].msg}`
  } catch {
    /* keep raw text */
  }
  return `${res.status}: ${detail}`
}

async function req<T>(path: string, init?: RequestInit, schema?: ZodType): Promise<T> {
  const res = await transportFetch(BASE + path, {
    headers: { 'content-type': 'application/json' },
    ...init,
  })
  if (!res.ok) throw new Error(await errorDetail(res))
  const data = await res.json()
  if (!schema) return data as T
  const parsed = schema.safeParse(data)
  if (!parsed.success) {
    const issue = parsed.error.issues[0]
    throw new Error(`API contract mismatch at ${path}: ${issue?.path.join('.') || '(root)'} — ${issue?.message ?? 'invalid shape'}`)
  }
  return parsed.data as T
}

const list = <T extends ZodType>(item: T) => item.array() as unknown as ZodType

/** Authenticated binary download (exports carry the bearer token, unlike a plain <a href>). */
type AgentStreamEvent = { type?: string; text?: string; reply?: string; detail?: string; conversationId?: string }

async function streamSSE(
  path: string,
  body: unknown,
  onEvent: (event: AgentStreamEvent) => void,
  signal?: AbortSignal,
): Promise<void> {
  const res = await fetch(path, {
    method: 'POST',
    credentials: 'include',
    headers: { 'content-type': 'application/json', accept: 'text/event-stream' },
    body: JSON.stringify(body),
    signal,
  })
  if (!res.ok) throw new Error(await errorDetail(res))
  const handleLine = (line: string) => {
    const clean = line.replace(/\r$/, '')
    if (!clean.startsWith('data:')) return
    const raw = clean.slice(5).trim()
    if (!raw || raw === '[DONE]') return
    try {
      const event = JSON.parse(raw) as AgentStreamEvent
      if (event && typeof event === 'object') onEvent(event)
    } catch {
      /* ignore keep-alive/comment frames */
    }
  }
  if (!res.body) {
    const text = await res.text()
    for (const line of text.split('\n')) handleLine(line)
    return
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    let newline = buffer.indexOf('\n')
    while (newline >= 0) {
      handleLine(buffer.slice(0, newline))
      buffer = buffer.slice(newline + 1)
      newline = buffer.indexOf('\n')
    }
  }
  buffer += decoder.decode()
  for (const line of buffer.split('\n')) handleLine(line)
}

async function reqBlob(path: string): Promise<Blob> {
  const res = await transportFetch(BASE + path, {})
  if (!res.ok) throw new Error(await errorDetail(res))
  return res.blob()
}

// ---------------------------------------------------------------- types

export type Settings = { name: string; timezone: string; stored?: boolean; onboarded?: boolean }
export type EmailPrefs = { configured: boolean; provider: string; fromAddress: string; enabled: boolean; hour: number; to: string }
export type Item = {
  id: string
  title: string
  notes: string
  status: 'open' | 'done'
  dueDate?: string | null
  priority: number
  createdAt?: string | null
  updatedAt?: string | null
  completedAt?: string | null
}
export type CalendarEvent = { id: string; title: string; date: string; start: string; end: string; allDay: boolean } // scaffold:calendar
export type CalendarStatus = { provider: string; configured: boolean; connected: boolean; lastSyncedAt?: string | null; events: CalendarEvent[]; syncError?: string } // scaffold:calendar
export type PushPrefs = { configured: boolean; publicKey: string | null; enabled: boolean; time: string; timezone: string; subscriptions: number } // scaffold:push

export type AuthUser = { id: string; email: string; name: string; hasPassword?: boolean; providers?: string[] }
export type AuthSession = { token: string; user: AuthUser }
export type SessionInfo = { authenticated: boolean; mode: string; required: boolean; user: AuthUser | null; isAdmin?: boolean }
export type OAuthProviderInfo = { id: string; label: string; configured?: boolean; dev: boolean; enabled: boolean } // scaffold:oauth
export type OAuthProvidersInfo = { providers: OAuthProviderInfo[]; devMode: boolean } // scaffold:oauth

// scaffold:agent:start
export type AgentChat = { reply: string; mode?: string }
export type AgentMessage = { role: string; text: string; ts?: string; id?: string }
export type AgentConversation = {
  id: string
  title: string
  createdAt?: string | null
  updatedAt?: string | null
  closed?: boolean
  closedAt?: string | null
  messageCount?: number
  preview?: string
}
export type AgentStatus = { mode: string; model: string | null; name?: string; notes?: number }
export type AgentInsight = {
  surface: string
  surfaceLabel: string
  title: string
  message: string
  tone: string
  chips: { label: string; prompt: string }[]
  generatedAt: string
}
export type AgentSummary = { headline: string; body: string; highlights: string[]; generatedAt: string }
export type AgentProposal = {
  id: string
  kind: string
  workflow?: string
  title: string
  summary: string
  rationale: string[]
  details: string[]
  payload?: Record<string, unknown>
  targetId?: string | null
  status: 'pending' | 'approved' | 'rejected' | string
  createdAt?: string | null
  decidedAt?: string | null
  result?: unknown
}
export type AgentSnapshot = {
  today?: string
  hour?: number
  profile?: { name?: string; timezone?: string }
  items?: { stats: { total: number; open: number; done: number; overdue: number; dueToday: number }; rows: unknown[] }
}
// scaffold:agent:end

// scaffold:admin:start
export type AdminOverview = {
  storage: string
  schemaVersion: number
  authRequired: boolean
  analyticsRetentionDays: number // scaffold:analytics
  counts: Record<string, number>
  generatedAt: string
  appUrl: string
}

export type AdminUser = {
  id: string
  email: string
  name: string
  providers: string[]
  hasPassword: boolean
  emailVerified: boolean
  createdAt: string
  onboarded: boolean
  timezone: string
  items: number
  sessions: number
}

export type AdminEvent = {
  id: string
  type: string
  at: string
  userId?: string | null
  userEmail?: string
  actor?: string
  requestId?: string
  payload?: unknown
}

export type AdminToolCall = {
  id: string
  tool: string
  at: string
  userId?: string | null
  userEmail?: string
  ok: boolean
  result?: string
  error?: string
  args?: unknown
  actor?: string
  requestId?: string
}

export type AdminAnalytics = {
  ok: boolean
  days: number
  from: string
  to: string
  generatedAt: string
  retentionDays: number
  totals: { pageviews: number; events: number; visitors: number; signedInEvents: number } // scaffold:analytics
  daily: { date: string; pageviews: number; events: number; visitors: number }[]
  pages: { path: string; pageviews: number; visitors: number }[]
  referrers: { host: string; pageviews: number }[]
  eventCounts: Record<string, number>
  breakdowns: Record<string, Record<string, Record<string, number>>>
}
// scaffold:admin:end

// ---------------------------------------------------------------- client

export const api = {
  // ---- auth ----
  authMe: () => req<SessionInfo>('/api/auth/me', undefined, AuthMeSchema),
  authRegister: (body: { email: string; password: string; name?: string; timezone?: string }) =>
    req<AuthSession>('/api/auth/register', { method: 'POST', body: JSON.stringify(body) }, AuthSessionSchema),
  authLogin: (body: { email: string; password: string }) => req<AuthSession>('/api/auth/login', { method: 'POST', body: JSON.stringify(body) }, AuthSessionSchema),
  authLogout: () => req('/api/auth/logout', { method: 'POST' }, OkSchema),
  authProviders: () => req<OAuthProvidersInfo>('/api/auth/providers', undefined, OAuthProvidersSchema), // scaffold:oauth
  oauthStartUrl: (provider: string) => `/api/auth/oauth/${encodeURIComponent(provider)}/start`, // scaffold:oauth
  changePassword: (currentPassword: string, newPassword: string) =>
    req<{ ok?: boolean; token: string }>('/api/auth/change-password', { method: 'POST', body: JSON.stringify({ currentPassword, newPassword }) }, PasswordChangedSchema),
  deleteAccount: (password = '') => req('/api/auth/me', { method: 'DELETE', body: JSON.stringify({ password }) }, OkSchema),

  // ---- settings + maintenance ----
  settings: () => req<Settings>('/api/settings', undefined, SettingsSchema),
  saveSettings: (s: { name: string; timezone: string }) => req<Settings>('/api/settings', { method: 'PUT', body: JSON.stringify(s) }, SettingsSchema),
  resetData: (keepSettings = true) => req<{ ok: boolean; removed: number }>('/api/reset', { method: 'POST', body: JSON.stringify({ keepSettings }) }, OkSchema),
  exportData: () => reqBlob('/api/export'),

  // ---- example domain: items ----
  items: (status?: 'open' | 'done') => req<Item[]>(status ? `/api/items?status=${status}` : '/api/items', undefined, list(ItemSchema)),
  item: (id: string) => req<Item>(`/api/items/${encodeURIComponent(id)}`, undefined, ItemSchema),
  createItem: (body: { title: string; notes?: string; dueDate?: string | null; priority?: number }) =>
    req<Item>('/api/items', { method: 'POST', body: JSON.stringify(body) }, ItemSchema),
  updateItem: (id: string, body: Partial<Pick<Item, 'title' | 'notes' | 'status' | 'dueDate' | 'priority'>>) =>
    req<Item>(`/api/items/${encodeURIComponent(id)}`, { method: 'PUT', body: JSON.stringify(body) }, ItemSchema),
  deleteItem: (id: string) => req(`/api/items/${encodeURIComponent(id)}`, { method: 'DELETE' }, OkSchema),

  // ---- email daily digest ----
  emailPrefs: () => req<EmailPrefs>('/api/email/prefs', undefined, EmailPrefsSchema),
  saveEmailPrefs: (body: { enabled: boolean; hour: number; to?: string }) =>
    req<EmailPrefs>('/api/email/prefs', { method: 'PUT', body: JSON.stringify(body) }, EmailPrefsSchema),
  emailTest: () => req<{ ok: boolean; provider?: string; to?: string; error?: string }>('/api/email/test', { method: 'POST' }),

  // scaffold:push:start
  // ---- push reminders ----
  pushPrefs: () => req<PushPrefs>('/api/push/prefs', undefined, PushPrefsSchema),
  savePushPrefs: (body: { enabled: boolean; time: string }) => req<PushPrefs>('/api/push/prefs', { method: 'PUT', body: JSON.stringify(body) }, PushPrefsSchema),
  savePushSubscription: (sub: { endpoint: string; keys: { p256dh: string; auth: string }; expirationTime?: number | null }) =>
    req<{ ok: boolean; subscriptions: number }>('/api/push/subscriptions', { method: 'POST', body: JSON.stringify(sub) }, PushSubscriptionsOutSchema),
  deletePushSubscription: (endpoint: string) =>
    req<{ ok: boolean; subscriptions: number }>('/api/push/subscriptions', { method: 'DELETE', body: JSON.stringify({ endpoint }) }, PushSubscriptionsOutSchema),
  testPush: () => req<{ ok: boolean; sent: number; failed: number; removed: number }>('/api/push/test', { method: 'POST' }, PushTestOutSchema),
  // scaffold:push:end

  // scaffold:calendar:start
  // ---- Google Calendar (read-only) ----
  calendarStatus: () => req<CalendarStatus>('/api/calendar/status', undefined, CalendarStatusSchema),
  calendarConnectUrl: () => req<{ url: string }>('/api/calendar/google/connect-url', { method: 'POST' }, CalendarConnectSchema),
  calendarSync: () => req<CalendarStatus>('/api/calendar/sync', { method: 'POST' }, CalendarStatusSchema),
  calendarDisconnect: () => req<CalendarStatus>('/api/calendar/disconnect', { method: 'POST' }, CalendarStatusSchema),
  // scaffold:calendar:end

  // scaffold:agent:start
  // ---- agent ----
  agentChat: (message: string, insightContext?: string, conversationId?: string) => {
    const body: Record<string, string> = { message }
    if (insightContext) body.insightContext = insightContext
    if (conversationId) body.conversationId = conversationId
    return req<AgentChat>('/api/agent/chat', { method: 'POST', body: JSON.stringify(body) }, AgentChatSchema)
  },
  agentChatStream: async (
    message: string,
    insightContext: string | undefined,
    conversationId: string | undefined,
    onDelta: (text: string) => void,
    signal?: AbortSignal,
  ): Promise<AgentChat> => {
    const body: Record<string, string> = { message }
    if (insightContext) body.insightContext = insightContext
    if (conversationId) body.conversationId = conversationId
    let reply = ''
    let failure = ''
    await streamSSE(
      '/api/agent/chat/stream',
      body,
      (event) => {
        if (event.type === 'delta' && typeof event.text === 'string') {
          reply += event.text
          onDelta(event.text)
        } else if (event.type === 'done' && typeof event.reply === 'string') {
          reply = event.reply
        } else if (event.type === 'error') {
          failure = typeof event.detail === 'string' ? event.detail : "The agent couldn't complete that turn — please try again."
        }
      },
      signal,
    )
    if (failure) throw new Error(failure)
    if (!reply.trim()) throw new Error('The agent returned an empty reply — please try again.')
    return { reply, mode: 'llm' }
  },
  agentSummary: () => req<AgentSummary>('/api/agent/summary', { method: 'POST' }, AgentSummarySchema),
  agentInsight: (surface: string, entityId?: string, date?: string) => {
    const params = new URLSearchParams({ surface })
    if (entityId) params.set('entityId', entityId)
    if (date) params.set('date', date)
    return req<AgentInsight>(`/api/agent/insight?${params.toString()}`, undefined, AgentInsightSchema)
  },
  agentConversations: () => req<AgentConversation[]>('/api/agent/conversations', undefined, list(AgentConversationSchema)),
  agentCreateConversation: (title?: string) =>
    req<AgentConversation>('/api/agent/conversations', { method: 'POST', body: JSON.stringify(title ? { title } : {}) }, AgentConversationSchema),
  agentConversationMessages: (id: string) =>
    req<AgentMessage[]>(`/api/agent/conversations/${encodeURIComponent(id)}/messages`, undefined, AgentHistorySchema),
  agentCloseConversation: (id: string) =>
    req<AgentConversation>(`/api/agent/conversations/${encodeURIComponent(id)}/close`, { method: 'POST' }, AgentConversationSchema),
  agentDeleteConversation: (id: string) =>
    req(`/api/agent/conversations/${encodeURIComponent(id)}`, { method: 'DELETE' }, OkSchema),
  agentHistory: (conversationId?: string) =>
    req<AgentMessage[]>(conversationId ? `/api/agent/history?conversationId=${encodeURIComponent(conversationId)}` : '/api/agent/history', undefined, AgentHistorySchema),
  agentClear: () => req('/api/agent/history', { method: 'DELETE' }, OkSchema),
  agentStatus: () => req<AgentStatus>('/api/agent/status', undefined, AgentStatusSchema),
  agentSnapshot: () => req<AgentSnapshot>('/api/agent/snapshot', undefined, AgentSnapshotSchema),
  proposals: (status?: 'pending' | 'approved' | 'rejected') =>
    req<AgentProposal[]>(status ? `/api/agent/proposals?status=${status}` : '/api/agent/proposals', undefined, list(AgentProposalSchema)),
  approveProposal: (id: string) => req<AgentProposal>(`/api/agent/proposals/${encodeURIComponent(id)}/approve`, { method: 'POST' }, AgentProposalSchema),
  rejectProposal: (id: string) => req<AgentProposal>(`/api/agent/proposals/${encodeURIComponent(id)}/reject`, { method: 'POST' }, AgentProposalSchema),
  runWeeklyReview: () => req<AgentProposal>('/api/agent/workflows/weekly-review', { method: 'POST' }, AgentProposalSchema),
  planItems: (body: { goal: string; notes?: string }) =>
    req<AgentProposal>('/api/agent/workflows/plan-items', { method: 'POST', body: JSON.stringify(body) }, AgentProposalSchema),
  workflowDailyBrief: () => req<AgentInsight>('/api/agent/workflows/daily-brief', { method: 'POST' }, AgentInsightSchema),
  // scaffold:agent:end

  // scaffold:admin:start
  // ---- admin ----
  adminOverview: () => req<AdminOverview>('/api/admin/overview'),
  adminUsers: () => req<{ total: number; users: AdminUser[] }>('/api/admin/users'),
  adminEvents: (opts: { limit?: number; type?: string } = {}) => {
    const params = new URLSearchParams()
    if (opts.limit) params.set('limit', String(opts.limit))
    if (opts.type) params.set('type', opts.type)
    const qs = params.toString()
    return req<{ total: number; allTotal: number; types: string[]; events: AdminEvent[] }>(`/api/admin/events${qs ? `?${qs}` : ''}`)
  },
  adminAnalytics: (days = 7) => req<AdminAnalytics>(`/api/admin/analytics?days=${days}`), // scaffold:analytics
  // scaffold:agent:start
  adminToolCalls: (opts: { limit?: number; tool?: string } = {}) => {
    const params = new URLSearchParams()
    if (opts.limit) params.set('limit', String(opts.limit))
    if (opts.tool) params.set('tool', opts.tool)
    const qs = params.toString()
    return req<{ total: number; allTotal: number; tools: string[]; calls: AdminToolCall[] }>(`/api/admin/tool-calls${qs ? `?${qs}` : ''}`)
  },
  // scaffold:agent:end
  // scaffold:admin:end
}
