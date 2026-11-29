// Fork #33: the in-app cards for the transaction delete tools. Synthetic data.
import { screen, waitFor } from '@testing-library/react'
import { describe, expect, it, vi } from 'vitest'
import { renderWithProviders, t } from '@/test/utils'
import { isProposalData } from '@/lib/agent-proposals'

const { request } = vi.hoisted(() => ({ request: vi.fn() }))
vi.mock('@/lib/api', () => ({
  default: { request },
  api: { request },
  accounts: {},
  budgets: {},
  categories: {},
  categoryGroups: {},
  goals: {},
  recurring: {},
  rules: {},
  transactions: {},
}))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/hooks/use-display-locale', () => ({ useDateLocale: () => 'en-GB', useDisplayLocale: () => 'en-US' }))

import { toast } from 'sonner'
import { ProposalCard } from '@/components/agents/proposal-card'
import { TRANSACTION_DELETE_KINDS } from './kinds'

const ANCHOR = '0b6f3c4e-9a51-4c1f-8f0e-2d7f6a1b3c5d'
const LAST = '5d2a7c1e-3b4f-4e6a-9c8d-1f2e3a4b5c6d'
const row = (id: string, parcel: string, date: string, amount: number, status: string, note?: string, note_code?: string) => ({
  id, parcel, date, amount, status, note, note_code, currency: 'USD', type: 'debit',
  description: 'Synthetic Appliance', account: 'Synthetic Card',
})
const cancel = {
  kind: 'cancel_installments',
  deleted: [row(ANCHOR, '3/4', '2026-12-15', 74.9, 'pending'), row(LAST, '4/4', '2027-01-15', 74.9, 'pending')],
  kept: [row('k1', '1/4', '2026-10-15', 75.04, 'posted'), row('k2', '2/4', '2026-11-15', 75.03, 'posted')],
  series_after: [{ parcels: 2, total: 150.07, reads: '2 charges totaling 150.07' }],
  amount_cancelled: 149.8,
  apply_endpoint: `POST /api/transactions/${ANCHOR}/cancel-installments`,
  apply_body: { transaction_ids: [ANCHOR, LAST] },
}

describe('transaction delete proposals', () => {
  it('are recognised as proposals', () => {
    for (const kind of TRANSACTION_DELETE_KINDS) expect(isProposalData({ kind })).toBe(true)
  })

  it('lists what is cancelled and what stays, and cancels exactly the parcels it listed', async () => {
    request.mockResolvedValue({ data: {} })
    const { user } = renderWithProviders(<ProposalCard toolCallId="call-cancel" data={cancel as never} />)
    expect(screen.getByText(t('fork.transactionDelete.proposal.cancel_installments'))).toBeInTheDocument()
    expect(screen.getByText(t('fork.transactionDelete.proposal.pill'))).toBeInTheDocument()
    expect(screen.getByText(
      'Synthetic Appliance on Synthetic Card: 2 parcels cancelled ($149.80). Left: 2 charges totaling $150.07.',
    )).toBeInTheDocument()
    expect(screen.getByText('3/4 · 15 Dec 2026 · Pending')).toBeInTheDocument()
    expect(screen.getByText('1/4 · 15 Oct 2026 · Posted')).toBeInTheDocument()
    expect(screen.getByText(t('fork.transactionDelete.proposal.stays'))).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Apply/ }))
    await waitFor(() => expect(request).toHaveBeenCalledWith({
      method: 'POST', url: `/transactions/${ANCHOR}/cancel-installments`, data: { transaction_ids: [ANCHOR, LAST] },
    }))
  })

  it('shows why a parcel stays, in the user\'s language', () => {
    const held = {
      ...cancel,
      kept: [
        row('k3', '2/4', '2026-11-15', 75.03, 'pending', 'Parcel 2 is dated 2026-11-15, today or earlier.', 'past_dated'),
        row('k4', '1/4', '2026-10-15', 75.04, 'pending', 'Parcel 1 is marked paid.', 'paid'),
      ],
    }
    renderWithProviders(<ProposalCard toolCallId="call-held" data={held as never} />)
    expect(screen.getByText(t('fork.transactionDelete.proposal.held.past_dated', { date: '15 Nov 2026' }))).toBeInTheDocument()
    expect(screen.getByText(t('fork.transactionDelete.proposal.held.paid'))).toBeInTheDocument()
    expect(screen.queryByText('Parcel 1 is marked paid.')).not.toBeInTheDocument()
  })

  it('deletes one row through the delete route, with its warnings and other transfer leg', async () => {
    request.mockClear()
    request.mockResolvedValue({ data: {} })
    const data = {
      kind: 'delete_transaction',
      deleted: [
        { ...row(ANCHOR, '', '2026-11-20', 300, 'posted'), parcel: undefined, description: 'Synthetic Transfer', account: 'Synthetic Checking', warnings: ['Backend text', 'Text of a newer code'], warning_codes: ['transfer_counterpart', 'newer_code'] },
        { ...row(LAST, '', '2026-11-20', 300, 'posted'), parcel: undefined, description: 'Synthetic Transfer', account: 'Synthetic Savings' },
      ],
      apply_endpoint: `DELETE /api/transactions/${ANCHOR}`,
    }
    const { user } = renderWithProviders(<ProposalCard toolCallId="call-delete" data={data as never} />)
    expect(screen.getByText(
      'Synthetic Transfer on Synthetic Checking: $300.00. Also its other transfer leg on Synthetic Savings.',
    )).toBeInTheDocument()
    expect(screen.getByText(t('fork.transactionDelete.proposal.warning.transfer_counterpart'))).toBeInTheDocument()
    expect(screen.getByText('Text of a newer code')).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: /Apply/ }))
    await waitFor(() => expect(request).toHaveBeenCalledWith({
      method: 'DELETE', url: `/transactions/${ANCHOR}`, params: { apply_to: 'this' },
    }))
  })

  it('follows no other route and sends no cancellation without parcels', async () => {
    request.mockClear()
    const foreign = { ...cancel, apply_endpoint: 'POST /api/admin/users' }
    const empty = { ...cancel, apply_body: {} }
    const { user } = renderWithProviders(
      <>
        <ProposalCard toolCallId="call-foreign" data={foreign as never} />
        <ProposalCard toolCallId="call-empty" data={empty as never} />
      </>,
    )
    for (const button of screen.getAllByRole('button', { name: /Apply/ })) await user.click(button)
    await waitFor(() => expect(toast.error).toHaveBeenCalledTimes(2))
    expect(request).not.toHaveBeenCalled()
  })
})
