import api from '@/lib/api'

import type {
  CashFlowEstimateResponse,
  DiscretionaryEstimateExplanation,
  EstimateMethod,
  ExcludedTransaction,
  ForecastSettings,
  ForecastSettingsUpdate,
} from './types'

export const forecastSettingsKey = ['fork', 'forecast-settings'] as const

export async function getForecastSettings(): Promise<ForecastSettings> {
  const { data } = await api.get('/forecast/settings')
  return data
}

export async function updateForecastSettings(update: ForecastSettingsUpdate): Promise<ForecastSettings> {
  const { data } = await api.put('/forecast/settings', update)
  return data
}

export async function listExcludedTransactions(): Promise<ExcludedTransaction[]> {
  const { data } = await api.get('/forecast/exclusions/transactions')
  return data
}

export async function getTransactionExclusion(transactionId: string): Promise<boolean> {
  const { data } = await api.get(`/forecast/exclusions/transactions/${transactionId}`)
  return data.excluded
}

export async function setTransactionExclusion(transactionId: string, excluded: boolean): Promise<boolean> {
  const url = `/forecast/exclusions/transactions/${transactionId}`
  const { data } = excluded ? await api.put(url) : await api.delete(url)
  return data.excluded
}

export interface EstimatePreview {
  months: number
  budgetForecast?: boolean
  accountIds?: string[]
  method?: EstimateMethod
  lookbackMonths?: number
  fixedAmount?: string
}

/** The Cash Flow estimate's explanation; method, period and amount preview unsaved settings. */
export async function previewCashFlowEstimate(preview: EstimatePreview): Promise<DiscretionaryEstimateExplanation> {
  const filtered = !!preview.accountIds && preview.accountIds.length > 0
  const { data } = await api.get('/forecast/discretionary-estimate', {
    params: {
      view: 'cash_flow',
      months: preview.months,
      ...(preview.budgetForecast ? { budget_forecast: true } : {}),
      ...(filtered ? { account_ids: preview.accountIds } : {}),
      ...(preview.method ? { method: preview.method } : {}),
      ...(preview.lookbackMonths ? { lookback_months: preview.lookbackMonths } : {}),
      ...(preview.fixedAmount ? { fixed_amount: preview.fixedAmount } : {}),
    },
    ...(filtered ? { paramsSerializer: { indexes: null as null } } : {}),
  })
  return data
}

/** The Cash Flow report with both "Include estimate" and "Include budgets" (a chosen method only). */
export async function cashFlowWithEstimateAndBudgets(
  months: number,
  interval: string,
  accountIds?: string[],
): Promise<CashFlowEstimateResponse> {
  const filtered = !!accountIds && accountIds.length > 0
  const { data } = await api.get('/reports/cash-flow', {
    params: { months, interval, baseline: true, budget_forecast: true, ...(filtered ? { account_ids: accountIds } : {}) },
    ...(filtered ? { paramsSerializer: { indexes: null as null } } : {}),
  })
  return data
}
