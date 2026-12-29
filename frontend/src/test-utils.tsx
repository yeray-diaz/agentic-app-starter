import { QueryClientProvider } from '@tanstack/react-query'
import { render } from '@testing-library/react'
import type { ReactElement } from 'react'
import { createQueryClient, setActiveQueryClient } from '~/lib/query'

/** Render a component inside a fresh TanStack Query provider for unit tests. */
export function renderWithQuery(ui: ReactElement) {
  const client = createQueryClient()
  setActiveQueryClient(client)
  return render(<QueryClientProvider client={client}>{ui}</QueryClientProvider>)
}
