// #117: the redesigned transaction dialog. Synthetic data.
import { fireEvent, screen, waitFor, within } from '@testing-library/react'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { TransactionDialog } from '@/components/transaction-dialog'
import { currencies, groups, payees, transactions } from '@/lib/api'
import { renderWithProviders, t } from '@/test/utils'
import type { Account, Transaction } from '@/types'

let preferences: Record<string, unknown> = { currency_display: 'USD' }
vi.mock('@/contexts/auth-context', () => ({
  useAuth: () => ({ user: { preferences }, updateUser: vi.fn() }),
}))
vi.mock('@/hooks/use-display-locale', () => ({
  useDateLocale: () => 'en-US',
  useDisplayLocale: () => 'en-US',
  useDisplayLocaleSettled: () => true,
}))
vi.mock('@/components/ui/date-picker-input', () => ({
  DatePickerInput: ({ value, onChange, placeholder }: { value: string; onChange: (v: string) => void; placeholder?: string }) => (
    <input type="date" value={value} aria-label={placeholder ?? 'date'} onChange={(e) => onChange(e.target.value)} />
  ),
}))

const accounts = [
  { id: 'acc-usd', name: 'Synthetic Checking', type: 'checking', currency: 'USD' },
  { id: 'acc-eur', name: 'Synthetic Euro', type: 'checking', currency: 'EUR' },
] as Account[]

function open(overrides: Partial<React.ComponentProps<typeof TransactionDialog>> = {}) {
  vi.spyOn(currencies, 'list').mockResolvedValue([
    { code: 'USD', symbol: '$', name: 'US Dollar', flag: '' },
    { code: 'EUR', symbol: 'E', name: 'Euro', flag: '' },
    { code: 'GBP', symbol: 'P', name: 'Pound', flag: '' },
  ] as never)
  vi.spyOn(payees, 'list').mockResolvedValue([])
  vi.spyOn(groups, 'list').mockResolvedValue([])
  const onSave = vi.fn()
  const onClose = vi.fn()
  const view = renderWithProviders(
    <TransactionDialog
      open
      onClose={onClose}
      transaction={null}
      categories={[]}
      categoryGroups={[]}
      accounts={accounts}
      onSave={onSave}
      loading={false}
      error={null}
      {...overrides}
    />,
  )
  return { ...view, onSave, onClose }
}

const dialog = () => screen.getByRole('dialog')
const fieldByLabel = (label: string) => within(dialog()).getByLabelText(label) as HTMLInputElement | HTMLSelectElement
const openMore = (user: ReturnType<typeof open>['user']) =>
  user.click(within(screen.getByTestId('transaction-more')).getAllByRole('button')[0])

beforeEach(() => {
  preferences = { currency_display: 'USD' }
})
afterEach(() => vi.restoreAllMocks())

describe('TransactionDialog redesign (#117)', () => {
  it('follows the account currency, and a deliberate currency survives an account change', async () => {
    const { user, onSave } = open()
    await user.type(fieldByLabel(t('transactions.amount')), '12')
    await user.type(fieldByLabel(t('transactions.description')), 'Synthetic coffee')
    await user.selectOptions(fieldByLabel(t('transactions.account')), 'acc-eur')
    await openMore(user)
    expect(fieldByLabel(t('transactions.currency'))).toHaveValue('EUR')

    await user.selectOptions(fieldByLabel(t('transactions.currency')), 'GBP')
    await user.selectOptions(fieldByLabel(t('transactions.account')), 'acc-usd')
    expect(fieldByLabel(t('transactions.currency'))).toHaveValue('GBP')

    await user.click(within(dialog()).getByRole('button', { name: t('common.save') }))
    expect(onSave.mock.calls[0][0]).toMatchObject({ currency: 'GBP', account_id: 'acc-usd' })
  })

  it('starts a future date as pending until the toggle is used', async () => {
    const { user, onSave } = open()
    const toggle = within(dialog()).getByTestId('status-toggle')
    expect(toggle).toHaveAttribute('aria-checked', 'false')
    fireEvent.change((within(dialog()).getByLabelText('date') as HTMLInputElement), { target: { value: '2999-01-01' } })
    expect(toggle).toHaveAttribute('aria-checked', 'true')
    await user.click(toggle) // chosen: posted
    fireEvent.change((within(dialog()).getByLabelText('date') as HTMLInputElement), { target: { value: '2999-02-01' } })
    expect(toggle).toHaveAttribute('aria-checked', 'false')
    await user.type(fieldByLabel(t('transactions.amount')), '5')
    await user.type(fieldByLabel(t('transactions.description')), 'Synthetic future')
    await user.selectOptions(fieldByLabel(t('transactions.account')), 'acc-usd')
    await user.click(within(dialog()).getByRole('button', { name: t('common.save') }))
    expect(onSave.mock.calls[0][0].status).toBe('posted')
  })

  it('asks before closing with unsaved changes, and closes at once when nothing changed', async () => {
    const { user, onClose } = open()
    await user.click(within(dialog()).getByRole('button', { name: t('common.cancel') }))
    expect(onClose).toHaveBeenCalledTimes(1)

    const second = open()
    await second.user.type(within(screen.getAllByRole('dialog').at(-1)!).getByLabelText(t('transactions.description')), 'Draft')
    await second.user.click(within(screen.getAllByRole('dialog').at(-1)!).getByRole('button', { name: t('common.cancel') }))
    expect(second.onClose).not.toHaveBeenCalled()
    expect(await screen.findByTestId('discard-dialog')).toBeInTheDocument()
    await second.user.click(screen.getByRole('button', { name: t('fork.transactionEntry.keepEditing') }))
    expect(second.onClose).not.toHaveBeenCalled()
  })

  it('discards when asked', async () => {
    const { user, onClose } = open()
    await user.type(fieldByLabel(t('transactions.description')), 'Draft')
    await user.click(within(dialog()).getByRole('button', { name: t('common.cancel') }))
    await user.click(await screen.findByRole('button', { name: t('fork.transactionEntry.discard') }))
    expect(onClose).toHaveBeenCalledTimes(1)
  })

  it('does not show an amount error while typing, only after leaving the field', async () => {
    const { user } = open()
    await user.type(fieldByLabel(t('transactions.amount')), '12..x')
    expect(within(dialog()).queryByRole('alert')).toBeNull()
    await user.tab()
    expect(within(dialog()).getByRole('alert')).toBeInTheDocument()
  })

  it('carries the amount and description to the Transfer tab and saves a transfer', async () => {
    const createTransfer = vi.spyOn(transactions, 'createTransfer').mockResolvedValue({} as never)
    const { user, onSave } = open()
    await user.type(fieldByLabel(t('transactions.amount')), '40')
    await user.type(fieldByLabel(t('transactions.description')), 'Synthetic move')
    await user.click(within(dialog()).getByTestId('type-tab-transfer'))
    expect(within(dialog()).getByTestId('type-tab-transfer')).toHaveAttribute('aria-selected', 'true')
    expect(fieldByLabel(new RegExp(t('transactions.transferAmount')) as unknown as string)).toHaveValue('40')
    expect(fieldByLabel(t('transactions.transferDescription'))).toHaveValue('Synthetic move')
    await user.selectOptions(fieldByLabel(t('transactions.transferToAccount')), 'acc-eur')
    await user.click(within(dialog()).getByRole('button', { name: t('common.save') }))
    await waitFor(() => expect(createTransfer).toHaveBeenCalled())
    expect(createTransfer.mock.calls[0][0]).toMatchObject({ amount: 40, description: 'Synthetic move', to_account_id: 'acc-eur' })
    expect(onSave).not.toHaveBeenCalled()
  })

  it('opens on the Transfer tab when asked and switches back to an income with what was typed', async () => {
    const { user } = open({ initialKind: 'transfer' })
    expect(within(dialog()).getByTestId('type-tab-transfer')).toHaveAttribute('aria-selected', 'true')
    await user.type(fieldByLabel(t('transactions.transferDescription')), 'Synthetic mix')
    await user.click(within(dialog()).getByTestId('type-tab-income'))
    expect(within(dialog()).getByTestId('type-tab-income')).toHaveAttribute('aria-selected', 'true')
    expect(fieldByLabel(t('transactions.description'))).toHaveValue('Synthetic mix')
  })

  it('sends an every-N-periods repeat with its interval', async () => {
    const { user, onSave } = open()
    await user.type(fieldByLabel(t('transactions.amount')), '300')
    await user.type(fieldByLabel(t('transactions.description')), 'Synthetic licence')
    await user.selectOptions(fieldByLabel(t('transactions.account')), 'acc-usd')
    await openMore(user)
    await user.click(within(dialog()).getByTestId('repeat-every'))
    await user.selectOptions(fieldByLabel(t('recurring.frequency')), 'yearly')
    const interval = within(dialog()).getByTestId('recurring-interval')
    await user.clear(interval)
    await user.type(interval, '2')
    await user.click(within(dialog()).getByRole('button', { name: t('common.save') }))
    expect(onSave.mock.calls[0][1]).toMatchObject({ frequency: 'yearly', interval: 2 })
  })

  it('offers Save and create another next to Save', async () => {
    const { user, onSave } = open()
    await user.type(fieldByLabel(t('transactions.amount')), '9')
    await user.type(fieldByLabel(t('transactions.description')), 'Synthetic one')
    await user.selectOptions(fieldByLabel(t('transactions.account')), 'acc-usd')
    await user.click(within(dialog()).getByTestId('save-and-another'))
    expect(onSave.mock.calls[0][4]).toBe('saveAndNew')
  })

  it('keeps notes on an edit when the preference hides them, and still shows a field that holds a value', async () => {
    preferences = { currency_display: 'USD', transaction_fields: { notes: 'hidden', payee: 'hidden' } }
    const tx = {
      id: 'tx-1', user_id: 'u', account_id: 'acc-usd', category_id: null, category: null, external_id: null,
      description: 'Synthetic rent', original_description: null, amount: 100, currency: 'USD', date: '2026-10-01',
      type: 'debit', source: 'manual', status: 'posted', payee: null, payee_id: null, payee_name: null,
      notes: 'kept #house', transfer_pair_id: null, amount_primary: null, fx_rate_used: null, fx_fallback: false,
    } as unknown as Transaction
    const { user, onSave } = open({ transaction: tx })
    await openMore(user)
    expect(fieldByLabel(new RegExp(t('transactions.notes')) as unknown as string)).toBeVisible()
    await user.click(within(dialog()).getByRole('button', { name: t('common.save') }))
    expect(onSave.mock.calls[0][0].notes).toBe('kept #house')
  })

  it('keeps the attachment area folded until the paperclip is used', async () => {
    const { user } = open()
    expect(dialog().querySelector('input[type="file"]')).toBeNull()
    await user.click(within(dialog()).getByTestId('attachments-toggle'))
    expect(dialog().querySelector('input[type="file"]')).not.toBeNull()
  })
})
