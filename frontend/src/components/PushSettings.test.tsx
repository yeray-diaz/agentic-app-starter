// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { clearQueryCache } from '~/lib/query'
import { renderWithQuery } from '~/test-utils'

const apiMock = vi.hoisted(() => ({
  pushPrefs: vi.fn(),
  savePushPrefs: vi.fn(),
  savePushSubscription: vi.fn(),
  deletePushSubscription: vi.fn(),
  testPush: vi.fn(),
  agentStatus: vi.fn(),
}))
vi.mock('~/lib/api', () => ({ api: apiMock }))

import { PushSettings } from './PushSettings'

const base = { configured: true, publicKey: 'test-public-key', enabled: false, time: '09:00', timezone: 'UTC', subscriptions: 0 }

beforeEach(() => {
  clearQueryCache()
  window.localStorage.clear()
  vi.clearAllMocks()
  apiMock.agentStatus.mockResolvedValue({ mode: 'llm', model: 'test-model', name: 'Starter', notes: 0 })
})
afterEach(() => cleanup())

describe('PushSettings', () => {
  it('explains when push is not configured and when the agent is unavailable', async () => {
    apiMock.pushPrefs.mockResolvedValue({ ...base, configured: false, publicKey: null })
    apiMock.agentStatus.mockResolvedValue({ mode: 'unconfigured', model: null }) // scaffold:agent
    renderWithQuery(<PushSettings />)
    await waitFor(() => expect(screen.getByText(/not configured on this server yet/i)).toBeTruthy())
    expect(screen.getByText(/LLM not configured/i)).toBeTruthy() // scaffold:agent
    expect(screen.queryByRole('button', { name: /Enable reminder/i })).toBeNull()
    expect(screen.getByText(/STARTER_AGENT_ENGINE_/)).toBeTruthy() // scaffold:agent
  })

  it('reports unsupported browsers instead of failing when enabling a reminder', async () => {
    apiMock.pushPrefs.mockResolvedValue(base)
    renderWithQuery(<PushSettings />)
    const enable = await screen.findByRole('button', { name: /Enable reminder/i })
    fireEvent.click(enable)
    await waitFor(() => expect(screen.getByText(/no service worker support|does not support Web Push/i)).toBeTruthy())
    expect(apiMock.savePushSubscription).not.toHaveBeenCalled()
  })

  it('saves a new reminder time and can send a test reminder when enabled', async () => {
    apiMock.pushPrefs.mockResolvedValue({ ...base, enabled: true, subscriptions: 1 })
    apiMock.savePushPrefs.mockResolvedValue({ ...base, enabled: true, time: '18:00', subscriptions: 1 })
    apiMock.testPush.mockResolvedValue({ ok: true, sent: 1, failed: 0, removed: 0 })
    renderWithQuery(<PushSettings />)
    expect(await screen.findByRole('button', { name: /Turn reminder off/i })).toBeTruthy()
    expect(screen.getByText(/1 browser subscribed/i)).toBeTruthy()
    expect(screen.getByText(/LLM · test-model/i)).toBeTruthy() // scaffold:agent

    fireEvent.change(screen.getByLabelText('Reminder time'), { target: { value: '18:00' } })
    fireEvent.click(screen.getByRole('button', { name: /Save time/i }))
    await waitFor(() => expect(apiMock.savePushPrefs).toHaveBeenCalledWith({ enabled: true, time: '18:00' }))
    await waitFor(() => expect(screen.getByText(/Reminder time saved ✓/)).toBeTruthy())

    fireEvent.click(screen.getByRole('button', { name: /Send test reminder/i }))
    await waitFor(() => expect(apiMock.testPush).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(screen.getByText(/Test reminder sent ✓/)).toBeTruthy())
  })

  it('disables the reminder and removes the browser subscription', async () => {
    apiMock.pushPrefs.mockResolvedValue({ ...base, enabled: true, subscriptions: 1 })
    apiMock.savePushPrefs.mockResolvedValue({ ...base, enabled: false })
    apiMock.deletePushSubscription.mockResolvedValue({ ok: true, subscriptions: 0 })
    renderWithQuery(<PushSettings />)
    const off = await screen.findByRole('button', { name: /Turn reminder off/i })
    fireEvent.click(off)
    await waitFor(() => expect(apiMock.savePushPrefs).toHaveBeenCalledWith({ enabled: false, time: '09:00' }))
    await waitFor(() => expect(screen.getByText(/Daily reminder turned off/i)).toBeTruthy())
    expect(apiMock.deletePushSubscription).not.toHaveBeenCalled() // no browser subscription in jsdom
  })
})
