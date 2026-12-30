/**
 * Runtime contracts for the API. The backend has Pydantic response models;
 * these zod schemas make sure the frontend fails loudly (not mysteriously)
 * when the two ever drift.
 */
import { z } from 'zod'

const loose = <T extends z.ZodRawShape>(shape: T) => z.object(shape).passthrough()

export const OkSchema = loose({ ok: z.boolean().optional() })

export const SettingsSchema = loose({
  name: z.string().default(''),
  timezone: z.string(),
  stored: z.boolean().optional(),
  onboarded: z.boolean().optional(),
})

export const EmailPrefsSchema = loose({
  configured: z.boolean(),
  provider: z.string().default('console'),
  fromAddress: z.string().default(''),
  enabled: z.boolean().default(true),
  hour: z.number().default(7),
  to: z.string().default(''),
})

export const ItemSchema = loose({
  id: z.string(),
  title: z.string(),
  notes: z.string().default(''),
  status: z.enum(['open', 'done']),
  dueDate: z.string().nullable().optional(),
  priority: z.number().default(2),
  createdAt: z.string().nullable().optional(),
  updatedAt: z.string().nullable().optional(),
  completedAt: z.string().nullable().optional(),
})

// scaffold:push:start
export const PushPrefsSchema = loose({
  configured: z.boolean(),
  publicKey: z.string().nullable(),
  enabled: z.boolean(),
  time: z.string(),
  timezone: z.string(),
  subscriptions: z.number(),
})
export const PushSubscriptionsOutSchema = loose({ ok: z.boolean(), subscriptions: z.number() })
export const PushTestOutSchema = loose({ ok: z.boolean(), sent: z.number(), failed: z.number(), removed: z.number() })
// scaffold:push:end

// scaffold:calendar:start
export const CalendarEventSchema = loose({
  id: z.string(),
  title: z.string(),
  date: z.string(),
  start: z.string().default(''),
  end: z.string().default(''),
  allDay: z.boolean().default(false),
})
export const CalendarStatusSchema = loose({
  provider: z.string().default('google'),
  configured: z.boolean(),
  connected: z.boolean(),
  lastSyncedAt: z.string().nullable().optional(),
  events: z.array(CalendarEventSchema).default([]),
  syncError: z.string().optional().default(''),
})
export const CalendarConnectSchema = loose({ url: z.string() })
// scaffold:calendar:end

// scaffold:agent:start
export const AgentChatSchema = loose({ reply: z.string(), mode: z.string().optional() })
export const AgentHistorySchema = z.array(loose({ role: z.string(), text: z.string(), ts: z.string().optional(), id: z.string().optional() }))
export const AgentConversationSchema = loose({
  id: z.string(),
  title: z.string(),
  createdAt: z.string().nullable().optional(),
  updatedAt: z.string().nullable().optional(),
  closed: z.boolean().optional(),
  closedAt: z.string().nullable().optional(),
  messageCount: z.number().optional(),
  preview: z.string().optional(),
})
export const AgentStatusSchema = loose({
  mode: z.string(),
  model: z.string().nullable(),
  name: z.string().optional(),
  notes: z.number().optional(),
})
export const AgentInsightSchema = loose({
  surface: z.string(),
  surfaceLabel: z.string(),
  title: z.string(),
  message: z.string(),
  tone: z.string(),
  chips: z.array(loose({ label: z.string(), prompt: z.string() })),
  generatedAt: z.string(),
})
export const AgentSummarySchema = loose({
  headline: z.string(),
  body: z.string(),
  highlights: z.array(z.string()).default([]),
  generatedAt: z.string(),
})
export const AgentProposalSchema = loose({
  id: z.string(),
  kind: z.string(),
  workflow: z.string().optional(),
  title: z.string(),
  summary: z.string().default(''),
  rationale: z.array(z.string()).default([]),
  details: z.array(z.string()).default([]),
  payload: z.record(z.string(), z.any()).default({}),
  targetId: z.string().nullable().optional(),
  status: z.string(),
  createdAt: z.string().nullable().optional(),
  decidedAt: z.string().nullable().optional(),
  result: z.any().optional(),
})
export const AgentSnapshotSchema = loose({
  today: z.string().optional(),
  hour: z.number().optional(),
  profile: loose({ name: z.string().optional(), timezone: z.string().optional() }).optional(),
  items: loose({ stats: loose({ total: z.number(), open: z.number(), done: z.number(), overdue: z.number(), dueToday: z.number() }), rows: z.array(z.any()) }).optional(),
})
// scaffold:agent:end

export const AuthUserSchema = loose({
  id: z.string(),
  email: z.string(),
  name: z.string().default(''),
  hasPassword: z.boolean().optional(),
  providers: z.array(z.string()).optional(),
})
export const AuthSessionSchema = loose({ token: z.string(), user: AuthUserSchema })
export const AuthMeSchema = loose({
  authenticated: z.boolean(),
  mode: z.string(),
  required: z.boolean(),
  user: AuthUserSchema.nullable(),
  isAdmin: z.boolean().optional(),
})
export const PasswordChangedSchema = loose({ ok: z.boolean().optional(), token: z.string() })
// scaffold:oauth:start
export const OAuthProviderSchema = loose({
  id: z.string(),
  label: z.string(),
  configured: z.boolean().optional(),
  dev: z.boolean(),
  enabled: z.boolean(),
})
export const OAuthProvidersSchema = loose({ providers: z.array(OAuthProviderSchema), devMode: z.boolean() })
// scaffold:oauth:end
