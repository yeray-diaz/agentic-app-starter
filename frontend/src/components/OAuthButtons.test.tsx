// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { OAuthButtons } from './OAuthButtons'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

describe('OAuthButtons', () => {
  it('renders a skeleton while provider status is loading', () => {
    const { container } = render(<OAuthButtons />)
    expect(container.querySelectorAll('.btn-oauth').length).toBe(2)
    expect(screen.queryByRole('button')).toBeNull()
  })

  it('enables configured providers, disables unconfigured ones and explains why', () => {
    render(
      <OAuthButtons
        info={{
          devMode: false,
          providers: [
            { id: 'google', label: 'Google', configured: true, dev: false, enabled: true },
            { id: 'apple', label: 'Apple', configured: false, dev: false, enabled: false },
          ],
        }}
      />,
    )
    const google = screen.getByRole('button', { name: 'Continue with Google' }) as HTMLButtonElement
    const apple = screen.getByRole('button', { name: 'Continue with Apple' }) as HTMLButtonElement
    expect(google.disabled).toBe(false)
    expect(apple.disabled).toBe(true)
    expect(screen.getByText(/not configured/i, { selector: 'span' })).toBeTruthy()
  })

  it('marks dev-mode providers and starts the server-side OAuth flow on click', () => {
    const assign = vi.fn()
    vi.stubGlobal('location', { ...window.location, assign })
    render(
      <OAuthButtons
        info={{
          devMode: true,
          providers: [
            { id: 'google', label: 'Google', configured: false, dev: true, enabled: true },
            { id: 'apple', label: 'Apple', configured: false, dev: true, enabled: true },
          ],
        }}
      />,
    )
    expect(screen.getByText('Dev sign-in is on.')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: 'Continue with Google (dev mode)' }))
    expect(assign).toHaveBeenCalledWith('/api/auth/oauth/google/start')
  })
})
