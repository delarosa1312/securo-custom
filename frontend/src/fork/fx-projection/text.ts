import { formatCurrency } from '@/lib/format'

import type { ProjectionRates } from './api'

/** Below 1, the currency's own decimals would round it away (1 CLP is R$ 0,0062, not R$ 0,01). */
function formatRate(rate: number, currency: string, locale: string): string {
  if (rate >= 1) return formatCurrency(rate, currency, locale)
  return new Intl.NumberFormat(locale, { style: 'currency', currency, maximumSignificantDigits: 2 }).format(rate)
}

/** "USD after today at today's rate: 1 USD = R$ 6,00 (20 Nov). Past balances use each day's rate." */
export function fxRuleText(
  data: ProjectionRates | undefined,
  locale: string,
  dateLocale: string,
  t: (key: string, options?: Record<string, unknown>) => string,
): string | null {
  if (!data || data.rates.length === 0) return null
  const currencies = new Intl.ListFormat(locale, { type: 'conjunction' }).format(data.rates.map((r) => r.currency))
  const rates = data.rates
    .map((r) => `1 ${r.currency} = ${formatRate(r.rate, data.primary_currency, locale)}`)
    .join(', ')
  const date = new Date(`${data.date}T00:00:00`).toLocaleDateString(dateLocale, { day: 'numeric', month: 'short' })
  return t('fork.projections.fxRule', { currencies, rates, date })
}
