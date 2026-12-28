import { describe, expect, it } from 'vitest'
import { formatApiError } from './errors'

describe('formatApiError', () => {
  it('strips the numeric prefix api.ts adds', () => {
    expect(formatApiError(new Error('409: An account with this email already exists'))).toBe('An account with this email already exists')
    expect(formatApiError('401: Invalid email or password')).toBe('Invalid email or password')
  })

  it('keeps messages without a prefix and falls back for empty values', () => {
    expect(formatApiError(new Error('Network down'))).toBe('Network down')
    expect(formatApiError('Error: plain text')).toBe('plain text')
    expect(formatApiError('')).toBe('Something went wrong')
    expect(formatApiError(null)).toBe('Something went wrong')
  })
})
