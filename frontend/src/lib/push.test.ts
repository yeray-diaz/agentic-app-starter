import { describe, expect, it } from 'vitest'
import { pushSupport, urlBase64ToUint8Array } from './push'

describe('push helpers', () => {
  it('decodes a base64url VAPID public key into bytes', () => {
    const bytes = urlBase64ToUint8Array('AQID-_8')
    expect(Array.from(bytes)).toEqual([1, 2, 3, 251, 255])
  })

  it('reports unsupported gracefully in jsdom (no service worker/push manager)', () => {
    const support = pushSupport()
    expect(support.supported).toBe(false)
    expect(support.reason).toBeTruthy()
  })
})
