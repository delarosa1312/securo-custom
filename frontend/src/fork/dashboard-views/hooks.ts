import { amountClass } from '@/fork/readability/amount-color'
// Fork #98: formatting and selection shared by the control-center widgets.
import { formatCurrency } from '@/lib/format'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { useAccountScope, type ScopeDefault } from '@/fork/account-scope'
import type { Selection } from './api'

/** Amount and date formatting with the privacy mask. */
export function useFormat(currency: string) {
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  return {
    money: (value: number, code = currency) => mask(formatCurrency(value, code, locale)),
    day: (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString(dateLocale, { day: '2-digit', month: 'short' }),
  }
}

/** A widget's own account selection (#96) and the month on screen, as one read. */
export function useViewSelection(viewId: string, month: string, fallback: ScopeDefault) {
  const scope = useAccountScope(viewId, { default: fallback })
  const selection: Selection = { month, accountIds: scope.queryIds, none: scope.isNone }
  return { scope, selection, key: [month, scope.accountIds, scope.isNone] as const, enabled: scope.ready && !scope.isNone }
}

/** A value in red when below zero, as the dashboard shows a negative balance. */
export function signedClass(value: number) {
  return amountClass(value, { neutral: 'text-foreground' })
}
