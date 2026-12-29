// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithQuery } from '~/test-utils'
import { clearQueryCache } from '~/lib/query'
import { EmailSettings } from './EmailSettings'

const apiMock = vi.hoisted(() => ({
  emailPrefs: vi.fn(),
  saveEmailPrefs: vi.fn(),
  emailTest: vi.fn(),
}))

vi.mock('~/lib/api', () => ({ api: apiMock }))

beforeEach(() => {
  clearQueryCache()
  apiMock.emailPrefs.mockReset().mockResolvedValue({ configured: true, provider: 'smtp', fromAddress: 'digest@example.com', enabled: true, hour: 7, to: 'owner@example.com' })
  apiMock.saveEmailPrefs.mockReset().mockResolvedValue({ configured: true, provider: 'smtp', fromAddress: 'digest@example.com', enabled: true, hour: 8, to: 'owner@example.com' })
  apiMock.emailTest.mockReset().mockResolvedValue({ ok: true, provider: 'smtp', to: 'owner@example.com', error: '' })
})
afterEach(() => cleanup())

describe('EmailSettings', () => {
  it('loads preferences, saves changes and sends a test email', async () => {
    renderWithQuery(<EmailSettings />)
    const toggle = await screen.findByRole('checkbox')
    expect((toggle as HTMLInputElement).checked).toBe(true)
    fireEvent.click(screen.getByRole('button', { name: /Send test email/i }))
    await waitFor(() => expect(apiMock.emailTest).toHaveBeenCalled())
    await screen.findByText(/Test email sent to owner@example.com/)
    fireEvent.click(screen.getByRole('button', { name: /Save email preferences/i }))
    await waitFor(() => expect(apiMock.saveEmailPrefs).toHaveBeenCalledWith({ enabled: true, hour: 7, to: 'owner@example.com' }))
    await screen.findByText(/Daily digest enabled at 08:00/)
  })
})
