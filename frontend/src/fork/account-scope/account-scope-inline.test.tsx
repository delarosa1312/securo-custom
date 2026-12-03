// Fork #118: the inline variant and the effective-scope sentence.
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import { renderWithProviders } from '@/test/utils'
import type { Account } from '@/types'
import { AccountScopeSelector, useAccountScope } from './index'
import { EffectiveScopeLine } from './effective-scope-line'

const mocks = vi.hoisted(() => ({ put: vi.fn(async () => ({})), accountsList: vi.fn() }))
vi.mock('@/lib/api', () => ({
  api: { put: mocks.put, delete: vi.fn() },
  accounts: { list: mocks.accountsList },
  uiLayouts: { get: async () => ({ dashboard: null, reports: null }) },
}))
vi.mock('@/hooks/use-mobile', () => ({ useIsMobile: () => false }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (v: string) => v }) }))
const filter = vi.hoisted(() => ({
  activeAccountIds: null as string[] | null,
  activeCollection: null as null | { id: string; name: string },
  collections: [{ id: 'col-1', name: 'Synthetic household', color: '#123456', account_ids: ['checking'], wallet_ids: [] }],
}))
vi.mock('@/contexts/collection-filter-context', () => ({ useCollectionFilter: () => filter }))

const account = (id: string, name: string): Account =>
  ({ id, name, display_name: null, type: 'checking', is_closed: false, currency: 'USD' }) as Account

function View({ urlCount = 0 }: { urlCount?: number }) {
  const scope = useAccountScope('transactions')
  return (
    <>
      <AccountScopeSelector
        scope={scope}
        variant="inline"
        balances={{ checking: { amount: '100', currency: 'USD', projected: '80' } }}
      />
      <EffectiveScopeLine scope={scope} urlAccountCount={urlCount} />
    </>
  )
}

beforeEach(() => {
  vi.clearAllMocks()
  filter.activeCollection = null
  mocks.accountsList.mockResolvedValue([account('checking', 'Synthetic checking'), account('card', 'Synthetic card')])
})

describe('inline account selection', () => {
  it('lists every account with its checkbox, balances included, and unticking one keeps it listed', async () => {
    const { user } = renderWithProviders(<View />)
    const box = await screen.findByRole('checkbox', { name: /Synthetic checking/ })
    expect(screen.getByRole('checkbox', { name: /Synthetic card/ })).toBeChecked()
    expect(box.closest('label')).toHaveTextContent('$100.00')
    expect(box.closest('label')).toHaveTextContent('$80.00')
    await user.click(box)
    await waitFor(() => expect(mocks.put).toHaveBeenCalled())
    expect(screen.getByRole('checkbox', { name: /Synthetic checking/ })).not.toBeChecked()
    expect(screen.getByRole('checkbox', { name: /Synthetic card/ })).toBeChecked()
  })

  it('names the source of the scope: the view, a Collection, or the link', async () => {
    const { unmount } = renderWithProviders(<View />)
    await waitFor(() => expect(screen.getByTestId('effective-scope-line')).toHaveTextContent('this view'))
    unmount()
    filter.activeCollection = { id: 'col-1', name: 'Synthetic household' }
    const second = renderWithProviders(<View />)
    await waitFor(() => expect(screen.getByTestId('effective-scope-line')).toHaveTextContent('within the Collection Synthetic household'))
    second.unmount()
    renderWithProviders(<View urlCount={2} />)
    await waitFor(() => expect(screen.getByTestId('effective-scope-line')).toHaveTextContent('2 accounts'))
    expect(screen.getByTestId('effective-scope-line')).toHaveTextContent('link or filter bar')
  })
})
