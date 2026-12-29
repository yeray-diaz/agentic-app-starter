// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { clearQueryCache } from '~/lib/query'
import { renderWithQuery } from '~/test-utils'

const apiMock = vi.hoisted(() => ({
  calendarStatus: vi.fn(),
  calendarConnectUrl: vi.fn(),
  calendarSync: vi.fn(),
  calendarDisconnect: vi.fn(),
}))
vi.mock('~/lib/api', () => ({ api: apiMock }))

import { GoogleCalendarSettings } from './GoogleCalendarSettings'

const base = { provider: 'google', configured: true, connected: false, events: [], syncError: '', lastSyncedAt: null }

beforeEach(() => {
  clearQueryCache()
  vi.clearAllMocks()
  window.history.replaceState({}, '', '/settings')
})
afterEach(() => cleanup())

describe('GoogleCalendarSettings', () => {
  it('offers connect when not connected and shows a friendly error if connect fails', async () => {
    apiMock.calendarStatus.mockResolvedValue(base)
    apiMock.calendarConnectUrl.mockRejectedValueOnce(new Error('400: Google Calendar isn’t configured on this server'))
    renderWithQuery(<GoogleCalendarSettings />)
    const btn = await screen.findByRole('button', { name: /Connect Google Calendar/i })
    await waitFor(() => expect((btn as HTMLButtonElement).disabled).toBe(false))
    fireEvent.click(btn)
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('configured'))
  })

  it('shows cached upcoming events when connected and can sync/disconnect', async () => {
    apiMock.calendarStatus.mockResolvedValue({
      ...base,
      connected: true,
      lastSyncedAt: '2026-12-28T18:00:00+00:00',
      events: [
        { id: 'e1', title: 'Design review', date: '2026-12-29', start: '10:00', end: '11:00', allDay: false },
        { id: 'e2', title: 'All-day offsite', date: '2026-12-30', start: '', end: '', allDay: true },
      ],
    })
    apiMock.calendarSync.mockResolvedValue({ ...base, connected: true, events: [] })
    apiMock.calendarDisconnect.mockResolvedValue(base)
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    renderWithQuery(<GoogleCalendarSettings />)
    await waitFor(() => expect(screen.getByText('Design review')).toBeTruthy())
    expect(screen.getByText('10:00–11:00')).toBeTruthy()
    expect(screen.getByText('All day')).toBeTruthy()

    fireEvent.click(screen.getByRole('button', { name: /Sync now/i }))
    await waitFor(() => expect(apiMock.calendarSync).toHaveBeenCalledTimes(1))
    await waitFor(() => expect(screen.getByRole('status').textContent).toContain('Calendar synced'))

    fireEvent.click(screen.getByRole('button', { name: /Disconnect/i }))
    await waitFor(() => expect(apiMock.calendarDisconnect).toHaveBeenCalledTimes(1))
  })

  it('renders an actionable link when sync reports the Calendar API is disabled', async () => {
    apiMock.calendarStatus.mockResolvedValue({
      ...base,
      connected: true,
      syncError: 'Google Calendar API is disabled. Enable it at https://console.developers.google.com/apis/api/calendar-json.googleapis.com/overview?project=123 then press Sync now.',
    })
    renderWithQuery(<GoogleCalendarSettings />)
    const link = await screen.findByRole('link', { name: /console\.developers\.google\.com/ })
    expect(link.getAttribute('href')).toContain('project=123')
  })

  it('explains when Google Calendar is not configured on the server', async () => {
    apiMock.calendarStatus.mockResolvedValue({ ...base, configured: false })
    renderWithQuery(<GoogleCalendarSettings />)
    await waitFor(() => expect(screen.getByText(/isn’t configured on this server/i)).toBeTruthy())
    expect(screen.queryByRole('button', { name: /Connect Google Calendar/i })).toBeNull()
  })
})
