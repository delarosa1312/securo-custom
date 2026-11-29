// Fork F-007: deleting a parcel from the account page or the dashboard asks for the scope. #44: a range where a
// parcel stays asks again, listing what goes and what stays. Synthetic data.
import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders, t } from '@/test/utils'
import type { Transaction } from '@/types'

const { get } = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('@/lib/api', () => ({ api: { get }, default: { get } }))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/hooks/use-display-locale', () => ({ useDateLocale: () => 'en-GB', useDisplayLocale: () => 'en-US' }))

import { toast } from 'sonner'
import { InstallmentDeleteScopeDialog } from './delete-scope'
import { useInstallmentDelete } from './use-installment-delete'

const parcel = {
  id: 'tx-3', description: 'Synthetic Chair', installment_series_id: 'series-1', installment_number: 3,
  total_installments: 5,
} as unknown as Transaction
const plain = { id: 'tx-9', description: 'Synthetic Bistro', installment_series_id: null } as unknown as Transaction

const row = (id: string, parcelLabel: string, date: string, extra: Record<string, unknown> = {}) => ({
  id, parcel: parcelLabel, date, amount: 100, status: 'pending', currency: 'USD', type: 'debit',
  description: 'Synthetic Chair', account: 'Synthetic Card', ...extra,
})
const deleted = [row('tx-3', '3/5', '2026-12-15'), row('tx-5', '5/5', '2027-02-15')]
const nothingKept = { kind: 'delete_scope', deleted }
const paidKept = {
  kind: 'delete_scope',
  deleted,
  kept: [row('tx-4', '4/5', '2027-01-15', { note: 'Parcel 4 is marked paid.', note_code: 'paid' })],
  series_after: [{ parcels: 4, total: 300, reads: '4 charges totaling 300.00', numbers: [1, 2, 4] }],
}

function Harness({ tx, remove }: { tx: Transaction; remove: (...args: unknown[]) => void }) {
  const seriesDelete = useInstallmentDelete(remove, false)
  return (
    <>
      <button onClick={() => seriesDelete.request(tx)}>delete</button>
      <InstallmentDeleteScopeDialog {...seriesDelete.dialogProps} />
    </>
  )
}

async function chooseScope(tx: Transaction, label: string) {
  const remove = vi.fn()
  const rendered = renderWithProviders(<Harness tx={tx} remove={remove} />)
  await rendered.user.click(screen.getByText('delete'))
  expect(screen.getByText(t('transactions.installmentScopeTitle'))).toBeInTheDocument()
  await rendered.user.click(screen.getByRole('button', { name: t(label) }))
  return { remove, user: rendered.user }
}

describe('installment delete scope', () => {
  beforeEach(() => {
    get.mockReset()
    vi.mocked(toast.error).mockReset()
  })

  it('deletes this one at once, without a preview', async () => {
    const { remove } = await chooseScope(parcel, 'transactions.installmentScopeThis')
    expect(remove).toHaveBeenCalledWith('tx-3', 'this')
    expect(get).not.toHaveBeenCalled()
  })

  it.each([
    ['transactions.installmentScopeFuture', 'future'],
    ['transactions.installmentScopeAll', 'all'],
  ])('with %s deletes at once when nothing in the range stays', async (label, scope) => {
    get.mockResolvedValue({ data: nothingKept })
    const { remove } = await chooseScope(parcel, label)
    expect(get).toHaveBeenCalledWith('/transactions/tx-3/delete-scope', { params: { apply_to: scope } })
    await waitFor(() => expect(remove).toHaveBeenCalledWith('tx-3', scope, 2))
    expect(screen.queryByText('Delete 2 installments?')).not.toBeInTheDocument()
  })

  it('asks again when a parcel stays, listing what goes and what stays', async () => {
    get.mockResolvedValue({ data: paidKept })
    const { remove, user } = await chooseScope(parcel, 'transactions.installmentScopeFuture')
    expect(await screen.findByText('Delete 2 installments?')).toBeInTheDocument()
    expect(screen.queryByText(t('transactions.installmentScopeTitle'))).not.toBeInTheDocument()
    expect(screen.getByText(
      'Synthetic Chair on Synthetic Card. Paid installments stay. Left: 1/4, 2/4, and 4/4, totaling $300.00.',
    )).toBeInTheDocument()
    expect(screen.getByText('3/5 · 15 Dec 2026 · Pending')).toBeInTheDocument()
    expect(screen.getByText('5/5 · 15 Feb 2027 · Pending')).toBeInTheDocument()
    expect(screen.getByText('4/5 · 15 Jan 2027 · Pending')).toBeInTheDocument()
    expect(screen.getByText(t('fork.transactionDelete.proposal.held.paid'))).toBeInTheDocument()
    expect(remove).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Delete 2' }))
    expect(remove).toHaveBeenCalledWith('tx-3', 'future', 2)
    expect(screen.queryByText('Delete 2 installments?')).not.toBeInTheDocument()
  })

  it('deletes nothing when the second dialog is cancelled', async () => {
    get.mockResolvedValue({ data: paidKept })
    const { remove, user } = await chooseScope(parcel, 'transactions.installmentScopeAll')
    await screen.findByText('Delete 2 installments?')
    await user.click(screen.getByRole('button', { name: t('common.cancel') }))
    expect(remove).not.toHaveBeenCalled()
    expect(screen.queryByText('Delete 2 installments?')).not.toBeInTheDocument()
  })

  it('says why when no parcel in the range is still to come', async () => {
    get.mockRejectedValue({
      response: { status: 400, data: { detail: 'No installment still to come (pending, dated after today, not marked paid) in this range' } },
    })
    const { remove } = await chooseScope(parcel, 'transactions.installmentScopeFuture')
    await waitFor(() => expect(toast.error).toHaveBeenCalledWith(t('fork.scopeDelete.nothingToCome')))
    expect(remove).not.toHaveBeenCalled()
  })

  it('deletes any other row at once, as before', async () => {
    const remove = vi.fn()
    const { user } = renderWithProviders(<Harness tx={plain} remove={remove} />)
    await user.click(screen.getByText('delete'))
    expect(remove).toHaveBeenCalledWith('tx-9', 'this')
    expect(screen.queryByText(t('transactions.installmentScopeTitle'))).not.toBeInTheDocument()
  })

  it('closes without deleting', async () => {
    const remove = vi.fn()
    const { user } = renderWithProviders(<Harness tx={parcel} remove={remove} />)
    await user.click(screen.getByText('delete'))
    await user.keyboard('{Escape}')
    expect(remove).not.toHaveBeenCalled()
    expect(screen.queryByText(t('transactions.installmentScopeTitle'))).not.toBeInTheDocument()
  })
})
