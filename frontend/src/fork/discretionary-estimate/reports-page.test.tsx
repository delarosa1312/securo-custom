import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import ReportsPage from '@/pages/reports'
import { renderWithProviders, t } from '@/test/utils'
import type { ReportResponse } from '@/types'

import type { CashFlowEstimateResponse, DiscretionaryEstimateExplanation, ForecastSettings } from './types'

const api = vi.hoisted(() => ({
  reports: { netWorth: vi.fn(), incomeExpenses: vi.fn(), cashFlow: vi.fn(), dataRange: vi.fn(), plugin: vi.fn() },
  info: { get: vi.fn() },
  plugins: { installed: vi.fn() },
  categories: { list: vi.fn() },
  timezones: { list: vi.fn().mockResolvedValue({ timezones: [], default: null }) },
  uiLayouts: { get: async () => ({ dashboard: null, reports: null }), save: async () => {}, reset: async () => {} },
}))
const budgets = vi.hoisted(() => ({ cashFlowWithBudgets: vi.fn() }))
const estimate = vi.hoisted(() => ({
  forecastSettingsKey: ['fork', 'forecast-settings'],
  getForecastSettings: vi.fn(),
  updateForecastSettings: vi.fn(),
  setTransactionExclusion: vi.fn(),
  previewCashFlowEstimate: vi.fn(),
  cashFlowWithEstimateAndBudgets: vi.fn(),
}))

vi.mock('@/lib/api', () => ({
  reports: api.reports, timezones: api.timezones, uiLayouts: api.uiLayouts, info: api.info, plugins: api.plugins,
  categories: api.categories,
}))
vi.mock('@/fork/cash-flow-budget/api', () => budgets)
vi.mock('@/fork/discretionary-estimate/api', () => estimate)
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/contexts/auth-context', () => ({ useAuth: () => ({ user: { preferences: { currency_display: 'USD' } } }) }))
vi.mock('@/fork/account-scope', () => ({
  VIEW_IDS: { reportsCashFlow: 'reports:cash-flow' },
  useAccountScope: () => ({ ready: true, isNone: false, queryIds: undefined, accountIds: null, queryKey: ['account-scope'], mode: 'all' }),
  AccountScopeSelector: () => null,
}))
vi.mock('@/fork/account-scope/effective-scope-line', () => ({ EffectiveScopeLine: () => null }))

vi.mock('@/contexts/collection-filter-context', () => ({
  useCollectionFilter: () => ({ activeAccountIds: null, activeWalletIds: null }),
}))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))

function report(type: string): ReportResponse {
  return {
    summary: { primary_value: 4820, change_amount: -180, change_percent: -3.6, breakdowns: [] },
    trend: [{ date: '2026-09-20', value: 4820, breakdowns: { inflow: 0, outflow: 40 }, change: null }],
    meta: { type, series_keys: ['balance'], currency: 'USD', interval: 'daily' },
    composition: [],
    category_trend: [],
  }
}

const settings = (method: ForecastSettings['method']): ForecastSettings => ({
  method, lookback_months: 6, fixed_amount: null, fixed_currency: null, excluded_category_ids: [],
  excluded_transaction_count: 0, is_default: method === 'securo',
})

const explanation: DiscretionaryEstimateExplanation = {
  method: 'median', currency: 'USD', lookback_months: 6, lookback_days: 103, window_from: '2026-03', window_to: '2026-08',
  months_used: 6, fixed_amount: null, refund_rule: 'category_month', current_month_rule: 'remaining', history: [],
  months: [{ month: '2026-09', estimate: '1225.00', spent_so_far: '400.00', forecast: '825.00', scheduled: '0.00',
    spread_from: '2026-09-13', spread_to: '2026-09-30', days: 18 }],
  total: '825.00', excluded_categories: [], excluded_transactions: [], largest_expenses: [], budgets_in_view: true, placement: 'subtracted',
  securo_daily_spending: null, securo_daily_income: null,
}

const combined = (): CashFlowEstimateResponse => ({ ...report('cash_flow'), discretionary_estimate: explanation })

beforeEach(() => {
  vi.useFakeTimers({ toFake: ['Date'] })
  vi.setSystemTime(new Date(2026, 8, 12, 12))
  vi.clearAllMocks()
  localStorage.clear()
  api.reports.netWorth.mockResolvedValue(report('net_worth'))
  api.reports.incomeExpenses.mockResolvedValue(report('income_expenses'))
  api.reports.cashFlow.mockResolvedValue(report('cash_flow'))
  api.reports.dataRange.mockResolvedValue({ min_date: null, max_date: null })
  api.info.get.mockResolvedValue({ features: { plugins: false } })
  api.plugins.installed.mockResolvedValue([])
  api.categories.list.mockResolvedValue([])
  budgets.cashFlowWithBudgets.mockResolvedValue(report('cash_flow'))
  estimate.cashFlowWithEstimateAndBudgets.mockResolvedValue(combined())
  estimate.previewCashFlowEstimate.mockResolvedValue(explanation)
})

afterEach(() => vi.useRealTimers())

async function openCashFlow() {
  const rendered = renderWithProviders(<ReportsPage />)
  await waitFor(() => expect(api.reports.netWorth).toHaveBeenCalled())
  await rendered.user.click(screen.getByRole('button', { name: t('reports.cashFlow') }))
  await waitFor(() => expect(api.reports.cashFlow).toHaveBeenCalled())
  await waitFor(() => expect(estimate.getForecastSettings).toHaveBeenCalled())
  return rendered
}

const budgetsButton = () => screen.getByRole('button', { name: t('fork.budgetForecast.toggle') })
const estimateButton = () => screen.getByRole('button', { name: t('reports.includeEstimate') })

describe('Cash Flow: estimate settings (F-003)', () => {
  it('with a chosen method, Include estimate and Include budgets stay on together', async () => {
    estimate.getForecastSettings.mockResolvedValue(settings('median'))
    const { user } = await openCashFlow()
    await user.click(estimateButton())
    await user.click(budgetsButton())
    expect(estimateButton()).toHaveAttribute('aria-pressed', 'true')
    expect(budgetsButton()).toHaveAttribute('aria-pressed', 'true')
    await waitFor(() => expect(estimate.cashFlowWithEstimateAndBudgets).toHaveBeenCalledWith(6, 'monthly', undefined))
    expect(await screen.findByTestId('cash-flow-estimate-panel')).toHaveTextContent('$1,225.00 a month')
  })

  it('with the Securo default they still exclude each other', async () => {
    estimate.getForecastSettings.mockResolvedValue(settings('securo'))
    const { user } = await openCashFlow()
    await user.click(estimateButton())
    await user.click(budgetsButton())
    expect(estimateButton()).toHaveAttribute('aria-pressed', 'false')
    expect(estimate.cashFlowWithEstimateAndBudgets).not.toHaveBeenCalled()
  })

  it('the gear opens the settings with a preview of the chosen method', async () => {
    estimate.getForecastSettings.mockResolvedValue(settings('median'))
    const { user } = await openCashFlow()
    await user.click(screen.getByTestId('estimate-settings-button'))
    expect(await screen.findByTestId('estimate-settings-dialog')).toHaveTextContent(t('fork.discretionaryEstimate.settings.title'))
    await waitFor(() => expect(screen.getByTestId('estimate-settings-preview')).toHaveTextContent('$1,225.00 a month'))
    expect(estimate.previewCashFlowEstimate).toHaveBeenCalledWith(expect.objectContaining({ months: 6, method: 'median', lookbackMonths: 6 }))
  })
})
