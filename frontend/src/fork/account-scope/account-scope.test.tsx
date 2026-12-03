// Fork #96: per-view account selection. Selecting writes only the view's own
// layout entry, never the available-balance setting or a Collection.
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import { renderWithProviders } from '@/test/utils'
import type { Account } from '@/types'
import { AccountScopeEmpty, AccountScopeSelector, useAccountScope } from './index'

const mocks = vi.hoisted(() => ({
  layouts: { dashboard: null, reports: null } as Record<string, unknown>,
  fail: false,
  put: vi.fn(async () => ({})),
  del: vi.fn(async () => ({})),
  accountsList: vi.fn(),
  accountsUpdate: vi.fn(),
  collectionsUpdate: vi.fn(),
}))
vi.mock('@/lib/api', () => ({
  api: { put: mocks.put, delete: mocks.del },
  accounts: { list: mocks.accountsList, update: mocks.accountsUpdate },
  collections: { update: mocks.collectionsUpdate },
  uiLayouts: { get: async () => { if (mocks.fail) throw new Error('offline'); return mocks.layouts } },
}))
vi.mock('@/hooks/use-mobile', () => ({ useIsMobile: () => false }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (v: string) => v }) }))
const filter = vi.hoisted(() => ({
  activeAccountIds: null as string[] | null,
  activeCollection: null as null | { id: string; name: string },
  collections: [
    { id: 'col-1', name: 'Synthetic household', color: '#123456', account_ids: ['checking', 'card'], wallet_ids: [] },
  ],
}))
vi.mock('@/contexts/collection-filter-context', () => ({ useCollectionFilter: () => filter }))

function account(id: string, name: string, type: string, include_in_available?: boolean): Account {
  return { id, name, display_name: null, type, is_closed: false, include_in_available, currency: 'USD' } as Account
}

const ACCOUNTS = [
  account('checking', 'Synthetic checking', 'checking'),
  account('reserve', 'Synthetic reserve', 'savings', false),
  account('card', 'Synthetic card', 'credit_card'),
]

function View({ id, fallback = 'all' as const }: { id: string; fallback?: 'all' | 'available' }) {
  const scope = useAccountScope(id, { default: fallback })
  return (
    <section aria-label={id}>
      <AccountScopeSelector scope={scope} balances={{ checking: { amount: '1250.50', currency: 'USD' } }} />
      <output data-testid={`${id}-ids`}>{JSON.stringify(scope.queryIds ?? 'all')}</output>
      {scope.isNone && <AccountScopeEmpty scope={scope} />}
    </section>
  )
}

const lastPut = () => (mocks.put.mock.calls.at(-1) as unknown as [string, { items: unknown[] }])

beforeEach(() => {
  vi.clearAllMocks()
  mocks.layouts = { dashboard: null, reports: null }
  mocks.fail = false
  filter.activeAccountIds = null
  filter.activeCollection = null
  mocks.accountsList.mockResolvedValue(ACCOUNTS)
})

describe('useAccountScope and AccountScopeSelector', () => {
  it('starts at the view default without saving anything', async () => {
    renderWithProviders(
      <>
        <View id="dashboard:spending-by-category" />
        <View id="ledger" fallback="available" />
      </>,
    )
    await waitFor(() => expect(screen.getByTestId('ledger-ids')).toHaveTextContent('["checking"]'))
    expect(screen.getByTestId('dashboard:spending-by-category-ids')).toHaveTextContent('"all"')
    expect(mocks.put).not.toHaveBeenCalled()
  })

  it('unticking an account saves a custom list for that view only', async () => {
    const { user } = renderWithProviders(
      <>
        <View id="dashboard:balance-flow" />
        <View id="transactions" />
      </>,
    )
    const [trigger] = await screen.findAllByRole('button', { name: /Accounts in this view: All accounts/ })
    await waitFor(() => expect(trigger).toBeEnabled())
    await user.click(trigger)
    expect(screen.getByText('$1,250.50')).toBeInTheDocument()
    await user.click(screen.getByRole('checkbox', { name: /Synthetic card/ }))

    await waitFor(() => expect(mocks.put).toHaveBeenCalled())
    expect(lastPut()).toEqual([
      '/ui/layouts/account_scopes',
      { items: [{ id: 'dashboard:balance-flow', scope: { mode: 'custom', account_ids: ['checking', 'reserve'] } }] },
      undefined,
    ])
    expect(screen.getByTestId('dashboard:balance-flow-ids')).toHaveTextContent('["checking","reserve"]')
    expect(screen.getByTestId('transactions-ids')).toHaveTextContent('"all"')
    expect(mocks.accountsUpdate).not.toHaveBeenCalled()
    expect(mocks.collectionsUpdate).not.toHaveBeenCalled()
  })

  it('shortcuts: available follows the setting, none never reaches the API, a Collection is copied', async () => {
    const { user } = renderWithProviders(<View id="dashboard:balance-flow" />)
    const trigger = await screen.findByRole('button', { name: /Accounts in this view/ })
    await waitFor(() => expect(trigger).toBeEnabled())
    await user.click(trigger)

    await user.click(screen.getByRole('button', { name: 'Available' }))
    expect(screen.getByTestId('dashboard:balance-flow-ids')).toHaveTextContent('["checking"]')
    await waitFor(() => expect(lastPut()[1].items).toEqual([{ id: 'dashboard:balance-flow', scope: { mode: 'available' } }]))

    await user.click(screen.getByRole('button', { name: 'None' }))
    expect(screen.getByTestId('dashboard:balance-flow-ids')).toHaveTextContent('"all"')
    expect(screen.getByText(/No accounts selected/)).toBeInTheDocument()

    await user.click(screen.getByRole('button', { name: 'Tick the accounts of Synthetic household' }))
    expect(screen.getByTestId('dashboard:balance-flow-ids')).toHaveTextContent('["checking","card"]')
    await waitFor(() =>
      expect(lastPut()[1].items).toEqual([
        { id: 'dashboard:balance-flow', scope: { mode: 'custom', account_ids: ['checking', 'card'] } },
      ]),
    )
    expect(mocks.collectionsUpdate).not.toHaveBeenCalled()
    expect(mocks.accountsUpdate).not.toHaveBeenCalled()
  })

  it('reads a saved selection and Reset forgets it', async () => {
    mocks.layouts = {
      dashboard: null,
      reports: null,
      account_scopes: [{ id: 'dashboard:balance-flow', scope: { mode: 'custom', account_ids: ['reserve'] } }],
    }
    const { user } = renderWithProviders(<View id="dashboard:balance-flow" />)
    await waitFor(() => expect(screen.getByTestId('dashboard:balance-flow-ids')).toHaveTextContent('["reserve"]'))
    await user.click(screen.getByRole('button', { name: /Accounts in this view: Synthetic reserve/ }))
    await user.click(screen.getByRole('button', { name: 'Reset' }))
    expect(screen.getByTestId('dashboard:balance-flow-ids')).toHaveTextContent('"all"')
    await waitFor(() => expect(mocks.del).toHaveBeenCalledWith('/ui/layouts/account_scopes', undefined))
  })

  it('choosing the view default saves nothing for it', async () => {
    mocks.layouts = {
      dashboard: null,
      reports: null,
      account_scopes: [{ id: 'other', scope: { mode: 'available' } }, { id: 'ledger', scope: { mode: 'available' } }],
    }
    const { user } = renderWithProviders(<View id="ledger" />)
    const trigger = await screen.findByRole('button', { name: /Accounts in this view: Available/ })
    await waitFor(() => expect(trigger).toBeEnabled())
    await user.click(trigger)
    await user.click(screen.getByRole('button', { name: 'All accounts' }))
    await waitFor(() => expect(mocks.put).toHaveBeenCalled())
    expect(lastPut()[1].items).toEqual([{ id: 'other', scope: { mode: 'available' } }])
  })

  it('a failed read shows the default and allows no saving', async () => {
    mocks.fail = true
    renderWithProviders(<View id="ledger" />)
    const trigger = await screen.findByRole('button', { name: /Accounts in this view/ })
    await waitFor(() => expect(screen.getByTestId('ledger-ids')).toHaveTextContent('"all"'))
    await new Promise((resolve) => setTimeout(resolve, 400))
    expect(trigger).toBeDisabled()
  })

  it('all follows the global Collection; a custom list does not', async () => {
    filter.activeAccountIds = ['card']
    filter.activeCollection = { id: 'col-1', name: 'Synthetic household' }
    mocks.layouts = {
      dashboard: null,
      reports: null,
      account_scopes: [{ id: 'ledger', scope: { mode: 'custom', account_ids: ['reserve'] } }],
    }
    renderWithProviders(
      <>
        <View id="dashboard:spending-by-category" />
        <View id="ledger" />
      </>,
    )
    await waitFor(() => expect(screen.getByTestId('ledger-ids')).toHaveTextContent('["reserve"]'))
    expect(screen.getByTestId('dashboard:spending-by-category-ids')).toHaveTextContent('["card"]')
  })
})
