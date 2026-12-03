// Fork #97: the ledger asks for its own saved accounts (#96, default "available"); the page's URL filter wins.
import { screen, waitFor } from '@testing-library/react'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { renderWithProviders } from '@/test/utils'

const ledger = vi.hoisted(() => ({ get: vi.fn(), confirm: vi.fn() }))
const scope = vi.hoisted(() => ({ value: {} as Record<string, unknown>, calls: [] as unknown[][] }))
vi.mock('./api', async (orig) => ({ ...(await orig<typeof import('./api')>()), ledgerApi: ledger }))
vi.mock('@/fork/account-scope', () => ({
  useAccountScope: (...args: unknown[]) => { scope.calls.push(args); return scope.value },
  AccountScopeSelector: () => <div data-testid="scope-selector" />,
  AccountScopeEmpty: () => <div data-testid="scope-empty" />,
}))
vi.mock('@/fork/account-scope/effective-scope-line', () => ({ EffectiveScopeLine: () => <div data-testid="scope-line" /> }))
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
vi.mock('@/hooks/use-mobile', () => ({ useIsMobile: () => false }))

import { LedgerView } from './ledger-page'

const page = { onOpenTransaction: vi.fn(), onDraft: vi.fn(), onDelete: vi.fn() }
const render = (accountIds: string[] = []) => renderWithProviders(
  <LedgerView
    from="2026-12-01" to="2026-12-31" month="2026-12" accountIds={accountIds} onScopeChange={vi.fn()}
    q="" categoryIds={[]} tags={[]} payeeId="" type="" status="" minAmount="" maxAmount="" canWrite page={page}
  />,
)

beforeEach(() => {
  vi.clearAllMocks()
  scope.calls = []
  scope.value = { ready: true, isNone: false, queryIds: ['acc-1'], accountIds: ['acc-1'], mode: 'available' }
  ledger.get.mockReturnValue(new Promise(() => {}))
})

describe('LedgerView accounts', () => {
  it('opens on the ledger view\'s own selection, available accounts by default', async () => {
    render()
    await waitFor(() => expect(ledger.get).toHaveBeenCalledWith(expect.objectContaining({ account_ids: ['acc-1'] })))
    expect(scope.calls[0]).toEqual(['ledger', { default: 'available' }])
    expect(screen.getByTestId('scope-selector')).toBeInTheDocument()
  })

  it('lets the page\'s explicit account filter win', async () => {
    render(['acc-9'])
    await waitFor(() => expect(ledger.get).toHaveBeenCalledWith(expect.objectContaining({ account_ids: ['acc-9'] })))
  })

  it('asks nothing while the selection is not known, and says so when it is empty', async () => {
    scope.value = { ready: false, isNone: false, queryIds: undefined, accountIds: null, mode: 'available' }
    const { unmount } = render()
    await new Promise((r) => setTimeout(r, 20))
    expect(ledger.get).not.toHaveBeenCalled()
    unmount()
    scope.value = { ready: true, isNone: true, queryIds: undefined, accountIds: [], mode: 'custom' }
    render()
    expect(screen.getByTestId('scope-empty')).toBeInTheDocument()
    expect(ledger.get).not.toHaveBeenCalled()
  })
})
