import type { ReportResponse } from '@/types'

import type { BudgetForecastExplanation } from '../cash-flow-budget/types'

// Exact decimals arrive as strings ("1225.00").
export const ESTIMATE_METHODS = ['securo', 'mean', 'median', 'trimmed_mean', 'fixed', 'budgets'] as const
export type EstimateMethod = (typeof ESTIMATE_METHODS)[number]
export const MIN_LOOKBACK_MONTHS = 1
export const MAX_LOOKBACK_MONTHS = 24

export interface ForecastSettings {
  method: EstimateMethod
  lookback_months: number
  fixed_amount: string | null
  fixed_currency: string | null
  excluded_category_ids: string[]
  excluded_transaction_count: number
  is_default: boolean
}

export interface ForecastSettingsUpdate {
  method?: EstimateMethod
  lookback_months?: number
  fixed_amount?: string
  fixed_currency?: string
  excluded_category_ids?: string[]
}

export interface ExcludedTransaction {
  transaction_id: string
  date: string
  description: string
  amount: string
  currency: string
  category_id: string | null
}

export interface EstimateHistoryMonth {
  month: string
  spending: string
  scheduled: string
  left_out_transactions: string
  left_out_categories: string
  budgeted: string
  refunds: string
  counted: string
}

export interface EstimateMonth {
  month: string
  estimate: string
  spent_so_far: string
  forecast: string
  /** Pending or later-dated spending of the same kind already in the projection for this month. */
  scheduled: string
  spread_from: string | null
  spread_to: string | null
  days: number
}

export interface LargeExpense {
  transaction_id: string
  date: string
  description: string
  category_id: string | null
  category_name: string | null
  amount: string
  left_out: boolean
}

export interface DiscretionaryEstimateExplanation {
  method: EstimateMethod
  currency: string
  lookback_months: number | null
  lookback_days: number | null
  window_from: string | null
  window_to: string | null
  months_used: number
  fixed_amount: string | null
  refund_rule: 'category_month'
  current_month_rule: 'remaining'
  history: EstimateHistoryMonth[]
  months: EstimateMonth[]
  total: string
  excluded_categories: { category_id: string; name: string }[]
  excluded_transactions: ExcludedTransaction[]
  largest_expenses: LargeExpense[]
  budgets_in_view: boolean
  /** "apart": a fixed amount under an account filter, shown in the panel and not subtracted. */
  placement: 'subtracted' | 'apart'
  securo_daily_spending: string | null
  securo_daily_income: string | null
}

export type CashFlowEstimateResponse = ReportResponse & {
  budget_forecast?: BudgetForecastExplanation
  discretionary_estimate?: DiscretionaryEstimateExplanation
}

/** With a chosen method "Include estimate" keeps the schedules, so it can sit beside "Include budgets". */
export const combinesWithBudgets = (settings: ForecastSettings | undefined) =>
  !!settings && settings.method !== 'securo'
