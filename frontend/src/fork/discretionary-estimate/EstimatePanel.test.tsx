import { describe, expect, it, vi } from 'vitest'
import { screen, within } from '@testing-library/react'

import { renderWithProviders, t } from '@/test/utils'

import { EstimatePanel } from './EstimatePanel'
import type { DiscretionaryEstimateExplanation, EstimateHistoryMonth } from './types'

// The synthetic example of docs/fork/guides/discretionary-estimate.md, catering marked.
const history = (month: string, spending: string, counted: string, extra: Partial<EstimateHistoryMonth> = {}) => ({
  month, spending, scheduled: '1500.00', left_out_transactions: '0.00', left_out_categories: '0.00',
  budgeted: '0.00', refunds: '0.00', counted, ...extra,
})

function explanation(overrides: Partial<DiscretionaryEstimateExplanation> = {}): DiscretionaryEstimateExplanation {
  return {
    method: 'median',
    currency: 'USD',
    lookback_months: 6,
    lookback_days: 173,
    window_from: '2026-05',
    window_to: '2026-10',
    months_used: 6,
    fixed_amount: null,
    refund_rule: 'category_month',
    current_month_rule: 'remaining',
    history: [
      history('2026-05', '2680.00', '1180.00'),
      history('2026-08', '7900.00', '1200.00', { left_out_transactions: '5200.00' }),
    ],
    months: [
      { month: '2026-11', estimate: '1225.00', spent_so_far: '900.00', forecast: '325.00', scheduled: '0.00',
        spread_from: '2026-11-21', spread_to: '2026-11-30', days: 10 },
      { month: '2026-12', estimate: '1225.00', spent_so_far: '0.00', forecast: '1225.00', scheduled: '0.00',
        spread_from: '2026-12-01', spread_to: '2026-12-31', days: 31 },
    ],
    total: '1550.00',
    excluded_categories: [{ category_id: 'c1', name: 'Travel' }],
    excluded_transactions: [{ transaction_id: 't1', date: '2026-08-14', description: 'Wedding catering',
      amount: '5200.00', currency: 'USD', category_id: null }],
    largest_expenses: [],
    budgets_in_view: false,
    placement: 'subtracted',
    securo_daily_spending: null,
    securo_daily_income: null,
    ...overrides,
  }
}

const renderPanel = (data = explanation(), onOpenSettings?: () => void) =>
  renderWithProviders(
    <EstimatePanel explanation={data} locale="en-US" dateLocale="en-US" onOpenSettings={onOpenSettings} />,
  )

describe('EstimatePanel', () => {
  it('names the method, the period, the monthly amount and the current month rule', () => {
    renderPanel()
    const panel = screen.getByTestId('cash-flow-estimate-panel')
    expect(panel).toHaveTextContent(t('fork.discretionaryEstimate.panelTitle'))
    expect(panel).toHaveTextContent('Median month of the last 6 complete months')
    expect(panel).toHaveTextContent('$1,225.00 a month')
    expect(screen.getByTestId('cash-flow-estimate-current')).toHaveTextContent(
      t('fork.discretionaryEstimate.currentMonth', {
        amount: '$1,225.00', spent: '$900.00', rest: '$325.00', from: 'Nov 21', to: 'Nov 30',
      }),
    )
    expect(panel).toHaveTextContent('December 2026 $1,225.00')
  })

  it('counts pending spending of the same kind in the current month', () => {
    const [current, next] = explanation().months
    renderPanel(explanation({ months: [{ ...current, scheduled: '200.00', forecast: '125.00' }, next] }))
    expect(screen.getByTestId('cash-flow-estimate-current')).toHaveTextContent(
      t('fork.discretionaryEstimate.currentMonthScheduled', {
        amount: '$1,225.00', spent: '$900.00', scheduled: '$200.00', rest: '$125.00', from: 'Nov 21', to: 'Nov 30',
      }),
    )
  })

  it('says when a fixed amount is shown apart under an account filter', () => {
    renderPanel()
    expect(screen.queryByTestId('cash-flow-estimate-apart')).toBeNull()
    renderPanel(explanation({ method: 'fixed', placement: 'apart' }))
    expect(screen.getByTestId('cash-flow-estimate-apart')).toHaveTextContent(t('fork.discretionaryEstimate.apartFixed'))
  })

  it('lists each history month and what was left out', () => {
    renderPanel()
    const row = screen.getByText(/august 2026/i).closest('tr') as HTMLElement
    expect(within(row).getAllByRole('cell').map((cell) => cell.textContent)).toEqual([
      'August 2026', '$7,900.00', '$1,500.00', '$5,200.00', '$1,200.00',
    ])
    expect(screen.getByTestId('cash-flow-estimate-left-out')).toHaveTextContent(
      'Left out: category Travel; Wedding catering, Aug 14 ($5,200.00).',
    )
    // No refunds in the period: no refunds column.
    expect(screen.queryByText(t('fork.discretionaryEstimate.refunds'))).toBeNull()
  })

  it('shows refunds and their rule when the period has some', () => {
    renderPanel(explanation({ history: [history('2026-06', '2740.00', '900.00', { refunds: '300.00' })] }))
    expect(screen.getByText(t('fork.discretionaryEstimate.refunds'))).toBeInTheDocument()
    expect(screen.getByText(t('fork.discretionaryEstimate.refundRule'))).toBeInTheDocument()
  })

  it('explains the Securo default without a history table', () => {
    renderPanel(explanation({ method: 'securo', lookback_days: 365, months: [], history: [] }))
    expect(screen.getByText(t('fork.discretionaryEstimate.introSecuro', { days: 365 }))).toBeInTheDocument()
    expect(screen.queryByRole('table')).toBeNull()
  })

  it('opens the settings from its link', async () => {
    const open = vi.fn()
    const { user } = renderPanel(explanation(), open)
    await user.click(screen.getByRole('button', { name: t('fork.discretionaryEstimate.openSettings') }))
    expect(open).toHaveBeenCalledOnce()
  })
})
