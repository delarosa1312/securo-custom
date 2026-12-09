// #152: one notice wherever a total left out foreign money for want of an exchange rate (D-049).
import { AlertCircle } from 'lucide-react'
import { useTranslation } from 'react-i18next'

export function MissingRateNotice({ currencies, testId = 'fork-missing-rate-notice' }: { currencies?: string[] | null; testId?: string }) {
  const { t } = useTranslation()
  if (!currencies || currencies.length === 0) return null
  return (
    <p data-testid={testId} className="flex items-start gap-1 text-xs text-amber-700 dark:text-amber-400">
      <AlertCircle size={12} className="mt-0.5 shrink-0" />
      <span>{t('fork.dashboardViews.unconverted', { currencies: currencies.join(', ') })}</span>
    </p>
  )
}
