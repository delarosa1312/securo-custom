// Fork #98: the control-center widgets show the server's figures for the widget's own selection. Synthetic data.
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor, within } from '@testing-library/react'

import { renderWithProviders } from '@/test/utils'
import { defaultLayout } from '@/lib/library'
import { currentMonth, shiftMonth } from '@/lib/month-utils'
import en from '@/fork/locales/en.json'
import ptBR from '@/fork/locales/pt-BR.json'
import type { AccountBalances, MonthFlow, Upcoming, UpcomingItem } from './api'
import { dashboardViews } from './api'
import { chartPoints, resultLines, seeAllLink } from './logic'
import { AccountBalancesWidget, BillsWidget, CashFlowWidget, CategoriesWidget, ResultsWidget, ThisMonthButton } from './index'

const mocks = vi.hoisted(() => ({
  get: vi.fn(),
  txGet: vi.fn(),
  scope: { ids: undefined as string[] | undefined, none: false, views: [] as string[] },
}))
vi.mock('@/lib/api', () => ({ default: { get: mocks.get }, transactions: { get: mocks.txGet }, accounts: { list: async () => [] }, budgets: { comparison: async () => [] } }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({ usePrivacyMode: () => ({ mask: (v: string) => v }) }))
vi.mock('@/fork/account-scope', () => ({
  useAccountScope: (viewId: string, options: { default?: string }) => {
    mocks.scope.views.push(`${viewId}:${options.default}`)
    return {
      viewId,
      accountIds: mocks.scope.none ? [] : (mocks.scope.ids ?? null),
      queryIds: mocks.scope.none ? undefined : mocks.scope.ids,
      isNone: mocks.scope.none,
      mode: mocks.scope.none ? 'custom' : 'all',
      ready: true,
      queryKey: [],
    }
  },
  AccountScopeSelector: () => <button type="button">Accounts</button>,
  AccountScopeEmpty: () => <p>No accounts selected</p>,
  showsScopeEmpty: (scope: { isNone: boolean; mode: string }) => scope.isNone && scope.mode === 'custom',
}))

// Scenario A (today 2026-11-20): checking 1,000.00; salary 2,500.00; installment 600.00; household 400.00;
// transfer 200.00 to savings; subscription 50.00. Checking alone ends at 2,250.00, with savings 2,450.00.
const BALANCES: AccountBalances = {
  month: '2026-11',
  currency: 'USD',
  confirmed_on: '2026-11-20',
  confirmed_kind: 'today',
  projected_on: '2026-11-30',
  has_projection: true,
  accounts: [
    { id: 'chk', name: 'Synthetic checking', display_name: null, type: 'checking', currency: 'USD', group: 'available', include_in_available: true, connected: false, confirmed: 1000, pending: 1900, scheduled: -650, projected: 2250, confirmed_primary: 1000, projected_primary: 2250, fx_fallback: false },
    { id: 'sav', name: 'Synthetic savings', display_name: null, type: 'savings', currency: 'USD', group: 'reserved', include_in_available: false, connected: false, confirmed: 0, pending: 0, scheduled: 200, projected: 200, confirmed_primary: 0, projected_primary: 200, fx_fallback: false },
  ],
  totals: {
    confirmed: 1000,
    projected: 2450,
    available: { confirmed: 1000, projected: 2250 },
    reserved: { confirmed: 0, projected: 200 },
    other: { confirmed: 0, projected: 0 },
    open_invoices: 0,
    unassigned: 0,
    assets: 0,
    fx_fallback: false,
  },
}

function item(over: Partial<UpcomingItem>): UpcomingItem {
  return {
    kind: 'pending', date: '2026-11-26', description: 'Synthetic item', amount: 0, currency: 'USD', amount_primary: null,
    direction: 'payable', transfer: null, counts: true, overdue: false, bucket: 'next_7_days', id: null, recurring_id: null,
    account_id: 'chk', account_name: 'Synthetic checking', counterpart_account_id: null, counterpart_account_name: null,
    category_id: null, category_name: null, category_icon: null, category_color: null, status: 'pending', frequency: null,
    installment_number: null, total_installments: null, invoice_id: null, ...over,
  }
}

const PAYABLES: Upcoming = {
  month: '2026-11', currency: 'USD', start: '2026-11-01', end: '2026-11-30', today: '2026-11-20',
  payables: { total: 1250, overdue: 0, count: 4, by_bucket: { next_7_days: 1000, later: 250 } },
  receivables: { total: 2500, overdue: 0, count: 1, by_bucket: { next_7_days: 2500 } },
  net: 1250, internal_transfers: 0, fx_adjustment: 0, unconverted_currencies: [], item_count: 4,
  items: [
    item({ id: 'tx-inst', description: 'Synthetic installment', amount: 600, installment_number: 3, total_installments: 10 }),
    item({ kind: 'recurring', recurring_id: 'rule-house', date: '2026-11-27', description: 'Synthetic household', amount: 400 }),
    item({ kind: 'recurring', recurring_id: 'rule-move', date: '2026-11-28', description: 'Synthetic transfer', amount: 200, transfer: 'out', counterpart_account_name: 'Synthetic savings', bucket: 'later' }),
  ],
}

const FLOW: MonthFlow = {
  month: '2026-11', currency: 'USD', today: '2026-11-20',
  opening: 1000, closing: 2250, confirmed_balance: 1000, confirmed_on: '2026-11-20',
  confirmed: { income: 0, expenses: 0, net: 0, transfers_in: 0, transfers_out: 0, internal_transfers: 0, other: 0 },
  projected: { income: 2500, expenses: 1050, net: 1450, transfers_in: 0, transfers_out: 200, internal_transfers: 0, other: 0 },
  fx_adjustment: 0,
  lowest: { date: '2026-11-20', balance: 1000, projected: false, income: 0, expenses: 0, transfers_in: 0, transfers_out: 0, movements: [] },
  first_negative: null,
  days: [
    { date: '2026-11-20', balance: 1000, projected: false, income: 0, expenses: 0, transfers_in: 0, transfers_out: 0, movements: [] },
    { date: '2026-11-25', balance: 3500, projected: true, income: 2500, expenses: 0, transfers_in: 0, transfers_out: 0, movements: [{ description: 'Synthetic salary', amount: 2500, kind: 'projected', transfer: null, account_name: 'Synthetic checking', id: 'tx-sal', recurring_id: null }] },
    { date: '2026-11-30', balance: 2250, projected: true, income: 0, expenses: 0, transfers_in: 0, transfers_out: 0, movements: [] },
  ],
}

const CATEGORIES = {
  month: '2026-11', currency: 'USD',
  income: [{ category_id: 'sal', name: 'Synthetic pay', icon: null, color: '#10b981', confirmed: 0, projected: 2500 }],
  expenses: [
    { category_id: 'rent', name: 'Synthetic rent', icon: null, color: '#6366f1', confirmed: 0, projected: 900 },
    { category_id: 'food', name: 'Synthetic food', icon: null, color: '#f59e0b', confirmed: 40, projected: 150 },
  ],
  income_total: { confirmed: 0, projected: 2500 }, expenses_total: { confirmed: 40, projected: 1050 },
}

function answer(url: string) {
  if (url.endsWith('/account-balances')) return { data: BALANCES }
  if (url.endsWith('/upcoming')) return { data: PAYABLES }
  if (url.endsWith('/month-flow')) return { data: FLOW }
  if (url.endsWith('/categories')) return { data: CATEGORIES }
  throw new Error(`unexpected ${url}`)
}

beforeEach(() => {
  vi.clearAllMocks()
  mocks.scope.ids = undefined
  mocks.scope.none = false
  mocks.scope.views = []
  mocks.get.mockImplementation(async (url: string) => answer(url))
})

describe('selection sent to the server', () => {
  it('omits account_ids for every account, repeats them for a list, and sends none for an empty one', async () => {
    await dashboardViews.accountBalances({ month: '2026-11', accountIds: undefined, none: false })
    await dashboardViews.accountBalances({ month: '2026-11', accountIds: ['chk', 'sav'], none: false })
    await dashboardViews.accountBalances({ month: '2026-11', accountIds: undefined, none: true })
    const sent = mocks.get.mock.calls.map((call) => call[1].params)
    expect(sent[0]).toEqual({ month: '2026-11-01' })
    expect(sent[1]).toEqual({ month: '2026-11-01', account_ids: ['chk', 'sav'] })
    expect(sent[2]).toEqual({ month: '2026-11-01', none: true })
    expect(mocks.get.mock.calls[1][1].paramsSerializer).toEqual({ indexes: null })
  })
})

describe('AccountBalancesWidget', () => {
  it('lists each account and the totals the dashboard card shows, with labelled dates', async () => {
    renderWithProviders(<AccountBalancesWidget month="2026-11" currency="USD" />)
    const totals = await screen.findByTestId('fork-account-balances-totals')
    expect(within(totals).getByText('Total').closest('tr')).toHaveTextContent('$1,000.00$2,450.00')
    expect(within(totals).getByText('Available').closest('tr')).toHaveTextContent('$1,000.00$2,250.00')
    expect(within(totals).getByText('Reserved').closest('tr')).toHaveTextContent('$0.00$200.00')
    expect(screen.getByText('Synthetic checking').closest('tr')).toHaveTextContent('$1,000.00$2,250.00')
    expect(screen.getByText('Confirmed Nov 20, projected to Nov 30')).toBeInTheDocument()
    expect(mocks.scope.views).toContain('dashboard:account-balances:all')
  })

  it('shows the other group, assets and schedules without an account so the total reconciles', async () => {
    mocks.get.mockImplementation(async () => ({ data: { ...BALANCES, totals: {
      ...BALANCES.totals, projected: 101650, other: { confirmed: -300, projected: -300 }, unassigned: -50, assets: 100000,
    } } }))
    renderWithProviders(<AccountBalancesWidget month="2026-11" currency="USD" />)
    const totals = await screen.findByTestId('fork-account-balances-totals')
    expect(within(totals).getByText('Other').closest('tr')).toHaveTextContent('-$300.00-$300.00')
    expect(within(totals).getByText('Assets').closest('tr')).toHaveTextContent('$100,000.00$100,000.00')
    expect(within(totals).getByText('Schedules without an account').closest('tr')).toHaveTextContent('-$50.00')
  })

  it('fetches nothing and says so when no account is selected', async () => {
    mocks.scope.none = true
    renderWithProviders(<AccountBalancesWidget month="2026-11" currency="USD" />)
    expect(await screen.findByText('No accounts selected')).toBeInTheDocument()
    expect(mocks.get).not.toHaveBeenCalled()
  })
})

describe('BillsWidget', () => {
  it('shows the total over every item, the buckets, the rows and how many are not shown', async () => {
    renderWithProviders(<BillsWidget direction="payable" month="2026-11" currency="USD" onOpenTransaction={vi.fn()} />)
    expect(await screen.findByTestId('fork-payables-total')).toHaveTextContent('$1,250.00')
    expect(screen.getByText('4 items')).toBeInTheDocument()
    expect(screen.getByText('Next 7 days $1,000.00')).toBeInTheDocument()
    expect(screen.getByText('Later $250.00')).toBeInTheDocument()
    expect(screen.getByText('Synthetic checking · 3/10')).toBeInTheDocument()
    expect(screen.getByText('to Synthetic savings')).toBeInTheDocument()
    expect(screen.getByText('1 more')).toBeInTheDocument()
    expect(mocks.get.mock.calls[0][1].params).toMatchObject({ direction: 'payable', limit: 6 })
    expect(mocks.scope.views).toContain('dashboard:payables:available')
  })

  it('opens a row that is a transaction in the existing dialog, and links a schedule to its page', async () => {
    const onOpen = vi.fn()
    const tx = { id: 'tx-inst', description: 'Synthetic installment' }
    mocks.txGet.mockResolvedValue(tx)
    const { user } = renderWithProviders(<BillsWidget direction="payable" month="2026-11" currency="USD" onOpenTransaction={onOpen} />)
    await user.click(await screen.findByText('Synthetic installment'))
    await waitFor(() => expect(onOpen).toHaveBeenCalledWith(tx))
    expect(mocks.txGet).toHaveBeenCalledWith('tx-inst')
    expect(screen.getByText('Synthetic household').closest('a')).toHaveAttribute('href', '/recurring')
  })

  it('says which currencies are left out of the total', async () => {
    mocks.get.mockImplementation(async () => ({ data: { ...PAYABLES, unconverted_currencies: ['JPY'] } }))
    renderWithProviders(<BillsWidget direction="payable" month="2026-11" currency="USD" onOpenTransaction={vi.fn()} />)
    expect(await screen.findByText('Not in the total: no exchange rate for JPY')).toBeInTheDocument()
  })

  it('"See all" opens the month\'s pending rows of that side in Transactions', async () => {
    renderWithProviders(<BillsWidget direction="receivable" month="2026-11" currency="USD" onOpenTransaction={vi.fn()} />)
    expect(await screen.findByText('See all')).toHaveAttribute('href', '/transactions?status=pending&type=credit&from=2026-11-01&to=2026-11-30')
    expect(seeAllLink('payable', '2026-02')).toBe('/transactions?status=pending&type=debit&from=2026-02-01&to=2026-02-28')
  })
})

describe('month flow', () => {
  it('the results lines add up to the balance at month end and hide empty transfer lines', () => {
    const lines = resultLines(FLOW)
    expect(lines.map((l) => l.key)).toEqual(['opening', 'income', 'expenses', 'net', 'transfers_out', 'closing'])
    const value = (key: string) => lines.find((l) => l.key === key)?.projected ?? 0
    expect(value('opening') + value('income') - value('expenses') - value('transfers_out')).toBe(value('closing'))
  })

  it('draws the line solid to today and dashed after, meeting at today', () => {
    const points = chartPoints(FLOW)
    expect(points.map((p) => [p.confirmed, p.projected])).toEqual([[1000, 1000], [null, 3500], [null, 2250]])
  })

  it('the Results widget shows confirmed to today and projected to the month end', async () => {
    renderWithProviders(<ResultsWidget month="2026-11" currency="USD" />)
    expect(await screen.findByTestId('fork-results-closing')).toHaveTextContent('Balance at month end$1,000.00$2,250.00')
    expect(screen.getByText('To Nov 20')).toBeInTheDocument()
    expect(screen.getByText('To Nov 30')).toBeInTheDocument()
  })

  it('a month not started yet shows one column, to its end', async () => {
    mocks.get.mockImplementation(async () => ({ data: {
      ...FLOW, month: '2026-12', today: '2026-11-20', confirmed_on: '2026-11-20',
      days: FLOW.days.map((d, i) => ({ ...d, date: `2026-12-${['01', '15', '31'][i]}`, projected: true })),
    } }))
    renderWithProviders(<ResultsWidget month="2026-12" currency="USD" />)
    expect(await screen.findByTestId('fork-results-closing')).toHaveTextContent('Balance at month end$2,250.00')
    expect(screen.queryByText('To Nov 20')).not.toBeInTheDocument()
  })

  it('the Cash flow widget names the start, the end and the lowest point with their dates', async () => {
    renderWithProviders(<CashFlowWidget month="2026-11" currency="USD" />)
    expect(await screen.findByTestId('fork-cash-flow-lowest')).toHaveTextContent('Lowest (Nov 20)$1,000.00')
    expect(screen.getByText('End (Nov 30)')).toBeInTheDocument()
    expect(screen.queryByTestId('fork-cash-flow-negative')).not.toBeInTheDocument()
  })
})

describe('dashboard', () => {
  it('a new user\'s default arrangement starts with the control center', () => {
    const ids = defaultLayout('dashboard').map((item) => item.id)
    expect(ids.slice(0, 6)).toEqual(['overview', 'fork-account-balances', 'fork-cash-flow', 'fork-payables', 'fork-receivables', 'fork-results'])
    expect(ids).not.toContain('fork-categories')
  })

  it('"This month" shows only away from the current month and goes back to it', async () => {
    const onSelect = vi.fn()
    const { user, rerender } = renderWithProviders(<ThisMonthButton month={shiftMonth(currentMonth(), -2)} onSelect={onSelect} />)
    await user.click(screen.getByRole('button', { name: 'This month' }))
    expect(onSelect).toHaveBeenCalledWith(currentMonth())
    rerender(<ThisMonthButton month={currentMonth()} onSelect={onSelect} />)
    expect(screen.queryByRole('button', { name: 'This month' })).not.toBeInTheDocument()
  })

  it('every control-center string exists in English and Brazilian Portuguese', () => {
    const keys = (node: unknown, prefix = ''): string[] =>
      node && typeof node === 'object'
        ? Object.entries(node).flatMap(([k, v]) => keys(v, `${prefix}${k}.`))
        : [prefix]
    expect(keys(ptBR.dashboardViews).sort()).toEqual(keys(en.dashboardViews).sort())
  })
})

describe('consolidated modes (#120)', () => {
  it('Results: summary shows the month net, chart draws the bars, a click asks to save the mode', async () => {
    const onConfig = vi.fn()
    const summary = renderWithProviders(<ResultsWidget month="2026-11" currency="USD" config={{ view: 'summary' }} onConfig={onConfig} />)
    const box = await screen.findByTestId('fork-results-summary')
    expect(box).toHaveTextContent('Net result to Nov 30')
    expect(box).toHaveTextContent('+$1,450.00')
    expect(box).toHaveTextContent('-$1,050.00')
    await summary.user.click(screen.getByRole('button', { name: 'Chart' }))
    expect(onConfig).toHaveBeenCalledWith({ view: 'chart' })
    summary.unmount()
    renderWithProviders(<ResultsWidget month="2026-11" currency="USD" config={{ view: 'chart' }} />)
    expect(await screen.findByTestId('fork-results-chart')).toBeInTheDocument()
    expect(screen.queryByTestId('fork-results-closing')).not.toBeInTheDocument()
  })

  it('Categories: a saved side and form decide what shows, and a click asks to save the change', async () => {
    const onConfig = vi.fn()
    const { user } = renderWithProviders(<CategoriesWidget month="2026-11" currency="USD" config={{ side: 'expenses', form: 'donut', basis: 'confirmed' }} onConfig={onConfig} />)
    expect(await screen.findByTestId('fork-categories-donut')).toBeInTheDocument()
    expect(screen.getByText('Synthetic food')).toBeInTheDocument()
    expect(screen.queryByText('Synthetic pay')).not.toBeInTheDocument()
    expect(screen.getAllByText('$40.00').length).toBeGreaterThan(0)
    await user.click(screen.getByRole('button', { name: 'Income' }))
    expect(onConfig).toHaveBeenCalledWith({ side: 'income' })
  })

  it('Bills: "both" asks for no side, lists both with signs, and shows both totals', async () => {
    mocks.get.mockImplementation(async () => ({ data: {
      ...PAYABLES,
      receivables: { total: 300, overdue: 0, count: 1, by_bucket: { later: 300 } },
      items: [...PAYABLES.items, { ...PAYABLES.items[0], id: 'tx-in', description: 'Synthetic refund', direction: 'receivable', amount: 300, amount_primary: 300 }],
    } }))
    renderWithProviders(<BillsWidget direction="payable" month="2026-11" currency="USD" config={{ direction: 'both' }} onOpenTransaction={vi.fn()} />)
    expect(await screen.findByTestId('fork-receivables-total')).toHaveTextContent('$300.00')
    expect(screen.getByTestId('fork-payables-total')).toHaveTextContent('$1,250.00')
    expect(screen.getByText('Upcoming')).toBeInTheDocument()
    expect(screen.getByText('Synthetic refund').closest('li')).toHaveTextContent('+$300.00')
    expect(mocks.get.mock.calls[0][1].params).not.toHaveProperty('direction')
  })

  it('Bills: the next-30-days window reads this and next month', async () => {
    renderWithProviders(<BillsWidget direction="payable" month="2026-11" currency="USD" config={{ window: 'rolling' }} onOpenTransaction={vi.fn()} />)
    await screen.findByTestId('fork-payables-total')
    const months = mocks.get.mock.calls.map((c) => c[1].params.month)
    expect(months).toEqual([`${currentMonth()}-01`, `${shiftMonth(currentMonth(), 1)}-01`])
    expect(mocks.get.mock.calls[0][1].params).toMatchObject({ direction: 'payable', limit: 500 })
  })
})
