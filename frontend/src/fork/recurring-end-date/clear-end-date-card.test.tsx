// Fork #36: an MCP proposal that removes a recurring end date reads as a removal on the in-app card and applies
// the same PATCH the Recurring edit dialog sends. Synthetic data.
import { screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/test/utils'

const { updateRecurring } = vi.hoisted(() => ({ updateRecurring: vi.fn() }))
vi.mock('@/lib/api', () => ({
  default: { post: vi.fn() },
  accounts: {},
  budgets: {},
  categories: {},
  categoryGroups: {},
  goals: {},
  recurring: { create: vi.fn(), update: updateRecurring },
  rules: {},
  transactions: {},
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/hooks/use-display-locale', () => ({ useDateLocale: () => 'en-GB', useDisplayLocale: () => 'en-US' }))

import { ProposalCard } from '@/components/agents/proposal-card'

describe('clearing a recurring end date from a proposal', () => {
  it.each([
    ['update_recurring_transaction', 'Synthetic Gym'],
    ['update_recurring_transfer', 'Savings plan'],
  ] as const)('%s shows the end date it removes and sends end_date null', async (kind, description) => {
    updateRecurring.mockReset()
    updateRecurring.mockResolvedValue({ id: 'rec-1' })
    const { user } = renderWithProviders(
      <ProposalCard
        toolCallId={`call-clear-${kind}`}
        data={{
          kind,
          target: { id: 'rec-1', description, amount: 30, end_date: '2027-06-30' },
          changes: { end_date: null },
        }}
      />,
    )
    expect(screen.getByText(new RegExp(`${description}.*end_date: 2027-06-30 → ∅`))).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Apply/ }))
    await waitFor(() => expect(updateRecurring).toHaveBeenCalledWith('rec-1', { end_date: null }))
  })
})
