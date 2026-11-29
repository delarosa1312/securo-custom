import { beforeEach, describe, expect, it, vi } from 'vitest'
import { screen, waitFor } from '@testing-library/react'

import { renderWithProviders, t } from '@/test/utils'

import { EstimateSettingsDialog } from './EstimateSettingsDialog'
import type { DiscretionaryEstimateExplanation, ForecastSettings } from './types'

const estimate = vi.hoisted(() => ({
  forecastSettingsKey: ['fork', 'forecast-settings'],
  getForecastSettings: vi.fn(),
  updateForecastSettings: vi.fn(),
  setTransactionExclusion: vi.fn(),
  previewCashFlowEstimate: vi.fn(),
}))
const categories = vi.hoisted(() => ({ list: vi.fn() }))

vi.mock('./api', () => estimate)
vi.mock('@/lib/api', () => ({ categories }))
vi.mock('@/hooks/use-display-locale', () => ({ useDisplayLocale: () => 'en-US', useDateLocale: () => 'en-US' }))
vi.mock('@/hooks/use-privacy-mode', () => ({
  usePrivacyMode: () => ({ mask: (value: string) => value, privacyMode: false, MASK: '••••' }),
}))

const saved: ForecastSettings = {
  method: 'median', lookback_months: 6, fixed_amount: null, fixed_currency: null,
  excluded_category_ids: ['travel'], excluded_transaction_count: 0, is_default: false,
}

const preview: DiscretionaryEstimateExplanation = {
  method: 'median', currency: 'USD', lookback_months: 6, lookback_days: null, window_from: '2026-05', window_to: '2026-10',
  months_used: 6, fixed_amount: null, refund_rule: 'category_month', current_month_rule: 'remaining', history: [],
  months: [{ month: '2026-11', estimate: '1225.00', spent_so_far: '900.00', forecast: '325.00', scheduled: '0.00',
    spread_from: '2026-11-21', spread_to: '2026-11-30', days: 10 }],
  total: '325.00', excluded_categories: [], excluded_transactions: [], budgets_in_view: false, placement: 'subtracted',
  largest_expenses: [{ transaction_id: 'tx1', date: '2026-08-14', description: 'Wedding catering', category_id: 'events',
    category_name: 'Events', amount: '5200.00', left_out: false }],
  securo_daily_spending: null, securo_daily_income: null,
}

beforeEach(() => {
  vi.clearAllMocks()
  estimate.getForecastSettings.mockResolvedValue(saved)
  estimate.previewCashFlowEstimate.mockResolvedValue(preview)
  estimate.updateForecastSettings.mockResolvedValue(saved)
  estimate.setTransactionExclusion.mockResolvedValue(true)
  categories.list.mockResolvedValue([
    { id: 'travel', name: 'Travel', is_ignored: false, treat_as_transfer: false },
    { id: 'events', name: 'Events', is_ignored: false, treat_as_transfer: false },
  ])
})

const renderDialog = (onClose = vi.fn()) => renderWithProviders(
  <EstimateSettingsDialog open onClose={onClose} months={6} budgetForecast={false} defaultCurrency="USD" />,
)

describe('EstimateSettingsDialog', () => {
  it('saves a fixed amount in the default currency, kept categories and a marked expense', async () => {
    const onClose = vi.fn()
    const { user } = renderDialog(onClose)
    expect(await screen.findByText('Travel')).toBeInTheDocument()
    await user.click(screen.getByRole('checkbox', {
      name: t('fork.discretionaryEstimate.settings.markLabel', { description: 'Wedding catering' }),
    }))
    await user.click(screen.getByRole('radio', { name: new RegExp(t('fork.discretionaryEstimate.method.fixed')) }))
    await user.type(screen.getByRole('spinbutton', { name: t('fork.discretionaryEstimate.settings.fixedAmount') }), '900')
    await user.click(screen.getByRole('button', { name: t('common.save') }))

    await waitFor(() => expect(estimate.updateForecastSettings).toHaveBeenCalledWith({
      method: 'fixed', lookback_months: 6, excluded_category_ids: ['travel'], fixed_amount: '900', fixed_currency: 'USD',
    }))
    expect(estimate.setTransactionExclusion).toHaveBeenCalledWith('tx1', true)
    await waitFor(() => expect(onClose).toHaveBeenCalled())
  })

  it('puts a category back and refuses to save a fixed method without an amount', async () => {
    const { user } = renderDialog()
    await user.click(await screen.findByRole('button', {
      name: t('fork.discretionaryEstimate.settings.removeCategory', { name: 'Travel' }),
    }))
    expect(screen.queryByText('Travel')).toBeNull()
    await user.click(screen.getByRole('radio', { name: new RegExp(t('fork.discretionaryEstimate.method.fixed')) }))
    expect(screen.getByRole('button', { name: t('common.save') })).toBeDisabled()
  })

  it('previews the chosen method on the Cash Flow horizon', async () => {
    renderDialog()
    await waitFor(() => expect(screen.getByTestId('estimate-settings-preview')).toHaveTextContent('$1,225.00 a month'))
    expect(screen.getByTestId('estimate-largest-expenses')).toHaveTextContent('Wedding catering')
  })

  it('previews unsaved categories and marks with the rest of the settings', async () => {
    const { user } = renderDialog()
    await user.click(await screen.findByRole('checkbox', {
      name: t('fork.discretionaryEstimate.settings.markLabel', { description: 'Wedding catering' }),
    }))
    await user.click(screen.getByRole('button', {
      name: t('fork.discretionaryEstimate.settings.removeCategory', { name: 'Travel' }),
    }))
    await waitFor(() => expect(estimate.previewCashFlowEstimate).toHaveBeenLastCalledWith(expect.objectContaining({
      method: 'median', excludedCategoryIds: [], marks: { tx1: true },
    })))
    expect(estimate.updateForecastSettings).not.toHaveBeenCalled()
    expect(estimate.setTransactionExclusion).not.toHaveBeenCalled()
  })
})
