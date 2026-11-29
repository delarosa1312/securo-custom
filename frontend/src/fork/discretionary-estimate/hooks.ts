import { useQuery } from '@tanstack/react-query'

import { forecastSettingsKey, getForecastSettings } from './api'
import { combinesWithBudgets } from './types'

/** Whether "Include estimate" may sit beside "Include budgets": only with a chosen method (layer rule). */
export function useEstimateCombinesWithBudgets(enabled: boolean): boolean {
  const { data } = useQuery({ queryKey: forecastSettingsKey, queryFn: getForecastSettings, enabled })
  return combinesWithBudgets(data)
}
