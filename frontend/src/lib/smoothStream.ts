export type SmoothStream = {
  push: (text: string) => void
  finish: () => Promise<void>
  cancel: () => void
}

/**
 * Reveal streamed text at a readable pace even when many SSE deltas arrive in one network burst.
 * This keeps the UI fluid instead of painting the whole reply in a single frame.
 */
export function createSmoothStream(
  onChunk: (text: string, first: boolean) => void,
  isActive: () => boolean,
): SmoothStream {
  let pending = ''
  let timer: ReturnType<typeof setInterval> | null = null
  let started = false
  let finished = false
  let resolveDrain: (() => void) | null = null

  const stop = () => {
    if (timer !== null) {
      clearInterval(timer)
      timer = null
    }
  }
  const settle = () => {
    if (resolveDrain) {
      const resolve = resolveDrain
      resolveDrain = null
      resolve()
    }
  }
  const flush = () => {
    if (!isActive()) {
      pending = ''
      stop()
      settle()
      return
    }
    if (pending) {
      const take = Math.max(1, Math.min(10, Math.ceil(pending.length / 16)))
      const piece = pending.slice(0, take)
      pending = pending.slice(take)
      onChunk(piece, !started)
      started = true
    }
    if (!pending) {
      stop()
      if (finished) settle()
    }
  }
  const start = () => {
    if (timer === null) timer = setInterval(flush, 28)
  }

  return {
    push(text) {
      if (!text || !isActive()) return
      pending += text
      start()
    },
    finish() {
      finished = true
      if (!pending) {
        stop()
        return Promise.resolve()
      }
      start()
      return new Promise<void>((resolve) => {
        resolveDrain = resolve
      })
    },
    cancel() {
      pending = ''
      finished = true
      stop()
      settle()
    },
  }
}
