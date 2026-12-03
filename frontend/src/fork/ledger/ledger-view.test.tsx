// Fork #97: the ledger screen draws the server's figures and rows; Confirm asks the paid date. Synthetic data.
import { screen, waitFor, within } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/test/utils'
import i18n from '@/lib/i18n'

const ledger = vi.hoisted(() => ({ get: vi.fn(), confirm: vi.fn() }))
const mobile = vi.hoisted(() => ({ value: false }))
vi.mock('./api', async (orig) => ({ ...(await orig<typeof import('./api')>()), ledgerApi: ledger }))
vi.mock('@/lib/api', () => ({
  default: {}, api: {},
  recurring: { list: vi.fn().mockResolvedValue([]), update: vi.fn() },
  transactions: { transferPair: vi.fn() },
  categories: { list: vi.fn().mockResolvedValue([]) },
  categoryGroups: { list: vi.fn().mockResolvedValue([]) },
  accounts: { list: vi.fn().mockResolvedValue([]) },
}))
vi.mock('@/pages/recurring', () => ({ RecurringForm: () => null }))
vi.mock('sonner', () => ({ toast: { success: vi.fn(), error: vi.fn() } }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (value: string) => value }) }))
vi.mock('@/hooks/use-mobile', () => ({ useIsMobile: () => mobile.value }))

import { actionsFor } from './actions'
import { LedgerScreen } from './ledger-view'
import type { LedgerFigures, LedgerResponse, LedgerRow } from './types'

const figures = (over: Partial<LedgerFigures> = {}): LedgerFigures => ({
  opening: '1000.00', income: '2500.00', expense: '1050.00', transfers_in: '0.00', transfers_out: '200.00',
  transfers_internal: '0.00', other: '0.00', adjustment: '0.00', net: '1250.00', closing: '2250.00', ...over,
})

const row = (over: Partial<LedgerRow>): LedgerRow => ({
  key: over.key ?? 'k', kind: 'transaction', state: 'pending_future', date: '2026-12-10', due_date: null,
  counts_from: null, description: 'Synthetic', account_id: 'acc-1', account_name: 'Synthetic Checking',
  category_id: null, category_name: null, type: 'debit', amount: '100.00', currency: 'USD', effect: '-100.00',
  confirmed_effect: '0.00', running_projected: '900.00', running_confirmed: '1000.00', direction: null,
  counterpart: null, recurring_id: null, nominal_date: null, transaction_id: null, installment_number: null,
  total_installments: null, invoice_id: null, invoice_number: null, is_ignored: false, transaction: null, ...over,
})

const response: LedgerResponse = {
  from_date: '2026-12-01', to_date: '2026-12-31', today: '2026-11-20', currency: 'USD', account_ids: null,
  confirmed: figures({ income: '0.00', expense: '0.00', transfers_out: '0.00', net: '0.00', closing: '1000.00' }),
  projected: figures(),
  accounts: [{ account_id: 'acc-1', name: 'Synthetic Checking', type: 'checking', currency: 'USD', confirmed: '1000.00', opening_projected: '1000.00', closing_projected: '2250.00' }],
  unassigned_projected: '0.00',
  rows: [
    row({ key: 'a', kind: 'occurrence', state: 'projected_recurring', date: '2026-12-05', description: 'Synthetic salary', type: 'credit', amount: '2500.00', effect: '2500.00', running_projected: '3500.00', recurring_id: 'rec-1', nominal_date: '2026-12-05' }),
    row({ key: 'b', description: 'Synthetic parcel', amount: '600.00', running_projected: '2900.00', installment_number: 3, total_installments: 10, transaction_id: 'tx-1', transaction: { id: 'tx-1', status: 'pending', date: '2026-12-10' } as LedgerRow['transaction'] }),
    row({ key: 'c', kind: 'occurrence', state: 'projected_recurring', date: '2026-12-15', description: 'Synthetic savings', amount: '200.00', running_projected: '2700.00', direction: 'out', counterpart: { account_id: 'acc-2', account_name: 'Synthetic Savings' }, recurring_id: 'rec-2' }),
  ],
  total_rows: 3, hidden_rows: 2, next_cursor: null, order: 'asc',
}

const page = { onOpenTransaction: vi.fn(), onDraft: vi.fn(), onDelete: vi.fn() }
const render = () => renderWithProviders(
  <LedgerScreen from="2026-12-01" to="2026-12-31" accountIds={[]} filters={{}} canWrite page={page} />,
)

beforeEach(() => {
  vi.clearAllMocks()
  mobile.value = false
  ledger.get.mockResolvedValue(response)
})

describe('LedgerScreen', () => {
  it('shows the opening balance, each row with the balance after it and the server totals', async () => {
    render()
    const rows = await screen.findAllByTestId('ledger-row')
    expect(rows).toHaveLength(3)
    expect(screen.getByTestId('ledger-opening')).toHaveTextContent('+$1,000.00')
    expect(rows.map((r) => within(r).getByTestId('ledger-running').textContent)).toEqual(['+$3,500.00', '+$2,900.00', '+$2,700.00'])
    expect(within(rows[1]).getByText('3/10')).toBeInTheDocument()
    expect(within(rows[2]).getByTestId('ledger-badge-transfer')).toHaveTextContent('To Synthetic Savings')
    const closing = screen.getByTestId('ledger-figure-closing')
    expect(closing).toHaveTextContent('+$1,000.00')
    expect(closing).toHaveTextContent('+$2,250.00')
    expect(screen.getByTestId('ledger-hidden-note')).toHaveTextContent('2 rows hidden by the filters')
    expect(ledger.get).toHaveBeenCalledWith(expect.objectContaining({ from: '2026-12-01', to: '2026-12-31', limit: 200 }))
  })

  it('confirms a pending row on the day it was paid, showing the expected day', async () => {
    ledger.confirm.mockResolvedValue({})
    const { user } = render()
    const rows = await screen.findAllByTestId('ledger-row')
    await user.click(within(rows[1]).getByTestId('ledger-row-menu'))
    await user.click(await screen.findByTestId('ledger-menu-confirm'))
    expect(await screen.findByTestId('ledger-confirm-expected')).toHaveTextContent('Dec 10, 2026')
    await user.click(screen.getByTestId('ledger-confirm-submit'))
    await waitFor(() => expect(ledger.confirm).toHaveBeenCalledWith('tx-1', '2026-11-20', undefined))
  })

  it('confirms both legs of a pending transfer', async () => {
    ledger.confirm.mockResolvedValue({})
    ledger.get.mockResolvedValue({
      ...response,
      rows: [row({ key: 't', description: 'Synthetic move', transaction_id: 'tx-9', counterpart: { account_id: 'acc-2', account_name: 'Synthetic Savings' }, direction: 'out', transaction: { id: 'tx-9', status: 'pending', date: '2026-12-10', transfer_pair_id: 'tx-10' } as LedgerRow['transaction'] })],
    })
    const { user } = render()
    const rows = await screen.findAllByTestId('ledger-row')
    await user.click(within(rows[0]).getByTestId('ledger-row-menu'))
    await user.click(await screen.findByTestId('ledger-menu-confirm'))
    await user.click(await screen.findByTestId('ledger-confirm-submit'))
    await waitFor(() => expect(ledger.confirm).toHaveBeenCalledWith('tx-9', '2026-11-20', 'tx-10'))
  })

  it('says why when the server refuses the range', async () => {
    ledger.get.mockRejectedValue({ isAxiosError: true, response: { status: 422, data: { detail: 'The range can cover at most 731 days' } } })
    render()
    expect(await screen.findByTestId('ledger-error')).toHaveTextContent('731 days')
  })

  it('stacks rows on a phone and keeps the running balance', async () => {
    mobile.value = true
    render()
    const rows = await screen.findAllByTestId('ledger-row')
    expect(within(rows[0]).getByTestId('ledger-running')).toHaveTextContent('+$3,500.00')
  })

  it('has the strings in pt-BR', () => {
    const pt = i18n.getFixedT('pt-BR')
    expect(pt('fork.ledger.figures.opening')).toBe('Saldo anterior')
    expect(pt('fork.ledger.view')).toBe('Extrato')
  })
})

describe('row actions', () => {
  it('offers what each row can do, and nothing that writes to a viewer', () => {
    const overdueTransfer = row({ kind: 'occurrence', state: 'overdue_occurrence', counterpart: { account_id: 'a', account_name: 'B' } })
    expect(actionsFor(overdueTransfer, true)).toEqual(['record', 'skip', 'changeFrom', 'end'])
    expect(actionsFor(row({ kind: 'occurrence', state: 'overdue_occurrence' }), true)).toContain('link')
    expect(actionsFor(row({ kind: 'occurrence', state: 'skipped' }), true)).toEqual(['unskip'])
    const pending = row({ transaction: { id: 't', status: 'pending' } as LedgerRow['transaction'] })
    expect(actionsFor(pending, true)).toEqual(['confirm', 'open', 'refund', 'delete'])
    expect(actionsFor(pending, false)).toEqual(['open'])
    const bankPending = row({ transaction: { id: 't', status: 'pending', source: 'sync' } as LedgerRow['transaction'] })
    expect(actionsFor(bankPending, true)).not.toContain('confirm')
    expect(actionsFor(row({ kind: 'occurrence', state: 'projected_recurring' }), false)).toEqual([])
    expect(actionsFor(row({ kind: 'adjustment', state: 'adjustment' }), true)).toEqual([])
  })
})
