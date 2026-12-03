import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'

import { TransactionDialog } from '@/components/transaction-dialog'
import { currencies, groups, payees } from '@/lib/api'
import { renderWithProviders, t } from '@/test/utils'
import type { Transaction } from '@/types'

// F-003: the "Leave out of forecasts" mark is saved only when the dialog's save is actually sent.
const api = vi.hoisted(() => ({ getTransactionExclusion: vi.fn(), setTransactionExclusion: vi.fn() }))
vi.mock('@/fork/discretionary-estimate/api', () => api)
vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { preferences: { currency_display: 'USD', transaction_fields: { accounting: 'always' } } } }),
}))
vi.mock('@/hooks/use-display-locale', () => ({
  useDateLocale: () => 'en-US',
  useDisplayLocale: () => 'en-US',
}))

const installment: Transaction = {
  id: 'tx-sofa-2', user_id: 'synthetic-user', account_id: 'acc-a', category_id: null, category: null,
  external_id: null, description: 'Synthetic sofa', original_description: null, amount: 300, currency: 'USD',
  date: '2026-10-15', type: 'debit', source: 'manual', status: 'posted', payee: null, payee_id: null,
  payee_name: null, notes: null, transfer_pair_id: null, amount_primary: null, fx_rate_used: null,
  fx_fallback: false, installment_number: 2, total_installments: 3, installment_total_amount: 900,
  installment_purchase_date: '2026-09-15', installment_series_id: 'series-sofa', bill_id: null,
  effective_bill_date: null, splits: [], is_ignored: false, reporting_date_override: null,
}

beforeEach(() => {
  vi.spyOn(currencies, 'list').mockResolvedValue([])
  vi.spyOn(payees, 'list').mockResolvedValue([])
  vi.spyOn(groups, 'list').mockResolvedValue([])
  api.getTransactionExclusion.mockResolvedValue(false)
  api.setTransactionExclusion.mockResolvedValue(true)
})
afterEach(() => vi.restoreAllMocks())

it('saves the mark only once the installment scope is chosen', async () => {
  const onSave = vi.fn()
  const { user } = renderWithProviders(
    <TransactionDialog
      open onClose={vi.fn()} transaction={installment} categories={[]} categoryGroups={[]}
      accounts={[{ id: 'acc-a', name: 'Alpha', type: 'checking', currency: 'USD' }]}
      onSave={onSave} loading={false} error={null}
    />,
  )
  const box = await screen.findByRole('checkbox', { name: new RegExp(t('fork.discretionaryEstimate.mark.label')) })
  await waitFor(() => expect(api.getTransactionExclusion).toHaveBeenCalledWith('tx-sofa-2'))
  await user.click(box)
  const description = screen.getByDisplayValue('Synthetic sofa')
  await user.clear(description)
  await user.type(description, 'Synthetic sofa and chairs')
  await user.click(screen.getByRole('button', { name: t('common.save') }))

  // The scope question is cancelled: nothing is saved, the mark neither.
  expect(await screen.findByText(t('transactions.installmentScopeTitle'))).toBeInTheDocument()
  await user.keyboard('{Escape}')
  await waitFor(() => expect(screen.queryByText(t('transactions.installmentScopeTitle'))).toBeNull())
  expect(onSave).not.toHaveBeenCalled()
  expect(api.setTransactionExclusion).not.toHaveBeenCalled()

  await user.click(screen.getByRole('button', { name: t('common.save') }))
  const scope = await screen.findByRole('dialog', { name: t('transactions.installmentScopeTitle') })
  await user.click(within(scope).getByRole('button', { name: t('transactions.installmentScopeThis') }))
  expect(onSave).toHaveBeenCalledTimes(1)
  expect(api.setTransactionExclusion).toHaveBeenCalledWith('tx-sofa-2', true)
})
