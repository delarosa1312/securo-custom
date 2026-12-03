// Fork #118: the collapsible financial context asks the ledger endpoint, with no rows, only while open.
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import { renderWithProviders } from '@/test/utils'
import { initialTransactionsView, storeTransactionsView } from './view-mode'

const ledger = vi.hoisted(() => ({ get: vi.fn() }))
vi.mock('./api', async (orig) => ({ ...(await orig<typeof import('./api')>()), ledgerApi: ledger }))
vi.mock('@/fork/account-scope/effective-scope-line', () => ({ EffectiveScopeLine: () => null }))
vi.mock('@/fork/account-scope', () => ({ AccountScopeSelector: () => null, AccountScopeEmpty: () => null, showsScopeEmpty: () => false }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (v: string) => v }) }))

import { TransactionsContextPanel } from './financial-context'

const figures = (closing: string) => ({
  opening: '1000', income: '500', expense: '200', transfers_in: '0', transfers_out: '0', transfers_internal: '0',
  other: '0', adjustment: '0', net: '300', closing,
})
const response = {
  from_date: '2026-12-01', to_date: '2026-12-31', today: '2026-12-03', currency: 'USD', account_ids: null,
  confirmed: figures('1100'), projected: figures('1300'), accounts: [], unassigned_projected: '0',
  rows: [], total_rows: 0, hidden_rows: 0, next_cursor: null, order: 'asc',
}
const scope = { viewId: 'transactions', accountIds: ['a1'], queryIds: ['a1'], isNone: false, ready: true } as never
const render = () => renderWithProviders(
  <TransactionsContextPanel
    scope={scope} selectable={false} explicitIds={[]} collectionIds={null}
    from="" to="" month="2026-12" onScopeChange={vi.fn()}
  />,
)

beforeEach(() => {
  localStorage.clear()
  vi.clearAllMocks()
  ledger.get.mockResolvedValue(response)
})

describe('financial context panel', () => {
  it('asks nothing while folded, then one row-less request for the month when opened', async () => {
    localStorage.setItem('securo.transactions.contextOpen', '0')
    const { user } = render()
    await new Promise((r) => setTimeout(r, 20))
    expect(ledger.get).not.toHaveBeenCalled()
    await user.click(screen.getByTestId('financial-context-toggle'))
    await waitFor(() => expect(ledger.get).toHaveBeenCalledTimes(1))
    expect(ledger.get).toHaveBeenCalledWith({ from: '2026-12-01', to: '2026-12-31', account_ids: undefined, limit: 1 })
    expect(await screen.findByTestId('context-total')).toHaveTextContent('1,300')
    expect(screen.getByTestId('context-results')).toBeInTheDocument()
  })
})

describe('panel default', () => {
  it('is open on a wide screen and asks at once', async () => {
    render()
    await waitFor(() => expect(ledger.get).toHaveBeenCalledTimes(1))
  })
})

describe('remembered Transactions mode', () => {
  it('uses the stored mode only when the link names none', () => {
    storeTransactionsView('ledger')
    expect(initialTransactionsView(null)).toBe('ledger')
    expect(initialTransactionsView('calendar')).toBe('calendar')
    expect(initialTransactionsView('list')).toBe('list')
  })
})
