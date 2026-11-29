import { useTranslation } from 'react-i18next'

import '@/fork/i18n'
import { formatCurrency } from '@/lib/format'

import { useProjectionRates } from './api'
import { fxRuleText } from './text'

/** The line under a chart: shown only when a foreign currency is in view. */
export function FxRuleLine({ accountIds, locale, dateLocale, enabled = true, className }: {
  accountIds?: string[]
  locale: string
  dateLocale: string
  enabled?: boolean
  className?: string
}) {
  const { t } = useTranslation()
  const { data } = useProjectionRates(accountIds, enabled)
  const text = fxRuleText(data, locale, dateLocale, t)
  if (!text) return null
  return (
    <p data-testid="fx-rule-line" className={className ?? 'px-4 pt-2 text-[11px] text-muted-foreground'}>
      {text}
    </p>
  )
}

/** The tooltip row: what the rate moving did to the balance held that day. Nothing when it did nothing. */
export function FxChangeRow({ value, currency, locale, masked, mask }: {
  value: unknown
  currency: string
  locale: string
  masked: boolean
  mask: string
}) {
  const { t } = useTranslation()
  if (typeof value !== 'number' || Math.round(value * 100) === 0) return null
  const amount = formatCurrency(value, currency, locale)
  return (
    <p data-testid="fx-change-row" className="text-xs text-muted-foreground">
      {t('fork.projections.fxChange')}: {masked ? mask : value > 0 ? `+${amount}` : amount}
    </p>
  )
}
