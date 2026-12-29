// #88: the in-app cards create schedules with their interval and say it. Synthetic data.
import { screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/test/utils'

const { createRecurring } = vi.hoisted(() => ({ createRecurring: vi.fn() }))
vi.mock('@/lib/api', () => ({
  default: { post: vi.fn() },
  accounts: {},
  budgets: {},
  categories: {},
  categoryGroups: {},
  goals: {},
  recurring: { create: createRecurring, update: vi.fn() },
  rules: {},
  transactions: {},
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/hooks/use-display-locale', () => ({ useDateLocale: () => 'en-GB', useDisplayLocale: () => 'en-US' }))

import { ProposalCard } from '@/components/agents/proposal-card'

const base = { description: 'Synthetic Licence', amount: 300, currency: 'USD', frequency: 'yearly', interval: 2, start_date: '2027-03-15' }

describe('interval on in-app proposals (#88)', () => {
  it('creates a plain schedule every 2 years', async () => {
    createRecurring.mockResolvedValue({ id: 'rec-licence' })
    const { user } = renderWithProviders(
      <ProposalCard
        toolCallId="call-create-licence"
        data={{ kind: 'create_recurring_transaction', proposed: { ...base, type: 'debit', account_id: 'acc-1', account_name: 'Synthetic Checking' } }}
      />,
    )
    expect(screen.getByText(/Every 2 years/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Apply/ }))
    await waitFor(() => expect(createRecurring).toHaveBeenCalledWith(expect.objectContaining({ frequency: 'yearly', interval: 2 })))
  })

  it('creates a transfer schedule every 2 years', async () => {
    createRecurring.mockReset()
    createRecurring.mockResolvedValue({ id: 'rec-plan' })
    const { user } = renderWithProviders(
      <ProposalCard
        toolCallId="call-create-plan"
        data={{
          kind: 'create_recurring_transfer',
          proposed: {
            ...base, from_account_id: 'acc-1', from_account_name: 'Synthetic Checking', to_account_id: 'acc-2',
            to_account_name: 'Synthetic Savings', destination_amount: null, destination_currency: 'USD',
            weekend_adjustment: 'none', day_of_month: 15, end_date: null,
          },
        }}
      />,
    )
    expect(screen.getByText(/to Synthetic Savings, Every 2 years/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Apply/ }))
    await waitFor(() => expect(createRecurring).toHaveBeenCalledWith(expect.objectContaining({ interval: 2 })))
  })
})
