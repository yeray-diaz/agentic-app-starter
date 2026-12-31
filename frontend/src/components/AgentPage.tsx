import { AgentPanel } from './AgentPanel'
import { TopBar } from './TopBar'

/** Dedicated agent page used on mobile, where the inline agent panel is hidden. */
export function AgentPage() {
  return (
    <div className="app-page min-h-screen">
      <TopBar />
      <main className="relative mx-auto w-full max-w-4xl px-3 py-4 sm:px-5 sm:py-6">
        <div className="glow -top-16 right-0 h-64 w-64" style={{ background: 'rgba(99,102,241,0.25)' }} aria-hidden="true" />
        <div className="agent-standalone relative">
          <AgentPanel />
        </div>
      </main>
    </div>
  )
}
