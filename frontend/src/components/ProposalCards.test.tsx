// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithQuery } from '~/test-utils'
import { clearQueryCache } from '~/lib/query'
import { ProposalCards } from './ProposalCards'

const apiMock = vi.hoisted(() => ({
  proposals: vi.fn(),
  approveProposal: vi.fn(),
  rejectProposal: vi.fn(),
}))

vi.mock('~/lib/api', () => ({ api: apiMock }))

const proposal = {
  id: 'p1',
  kind: 'item_plan',
  workflow: 'weekly_review',
  title: 'Plan the launch checklist',
  summary: 'Add the three next steps for launch week.',
  rationale: ['Launch is next week'],
  details: ['Draft checklist'],
  payload: { items: [{ title: 'Draft checklist', priority: 1 }] },
  status: 'pending',
}

beforeEach(() => {
  clearQueryCache()
  apiMock.proposals.mockReset().mockResolvedValue([proposal])
  apiMock.approveProposal.mockReset().mockResolvedValue({ ...proposal, status: 'approved' })
  apiMock.rejectProposal.mockReset().mockResolvedValue({ ...proposal, status: 'rejected' })
})
afterEach(() => cleanup())

describe('ProposalCards', () => {
  it('renders a pending proposal with details and approves it', async () => {
    renderWithQuery(<ProposalCards />)
    await screen.findByText('Plan the launch checklist')
    expect(screen.getByText('Launch is next week')).toBeTruthy()
    expect(screen.getByText('Draft checklist')).toBeTruthy()
    fireEvent.click(screen.getByRole('button', { name: /Approve & apply/i }))
    await waitFor(() => expect(apiMock.approveProposal).toHaveBeenCalledWith('p1'))
    await screen.findByText(/Approved/)
  })

  it('rejects a proposal', async () => {
    renderWithQuery(<ProposalCards />)
    await screen.findByText('Plan the launch checklist')
    fireEvent.click(screen.getByRole('button', { name: /Reject/i }))
    await waitFor(() => expect(apiMock.rejectProposal).toHaveBeenCalledWith('p1'))
    await screen.findByText(/Rejected/)
  })

  it('supports custom display adapters for app-specific proposals', async () => {
    renderWithQuery(
      <ProposalCards
        load={async () => [{ id: 'x1', kind: 'item_plan', title: 'Custom title', rationale: 'One-line reason', status: 'pending' }]}
        renderDetails={(p) => <div data-testid="custom-detail">{p.id}</div>}
        noticeFor={() => 'Custom notice'}
      />,
    )
    await screen.findByText('Custom title')
    expect(screen.getByText('One-line reason')).toBeTruthy()
    expect(screen.getByTestId('custom-detail').textContent).toBe('x1')
  })
})
