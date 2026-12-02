import type { TFunction } from 'i18next'

/** Fork #88: the backend's limit (migration f006). */
export const MAX_INTERVAL = 24

const UNITS: Record<string, string> = {
  weekly: 'week', biweekly: 'twoWeeks', monthly: 'month', quarterly: 'quarter', semiannual: 'halfYear', yearly: 'year',
}

export function unitKey(frequency: string): string {
  return UNITS[frequency] ?? 'month'
}

/** The list's frequency label: upstream's for every period, "Every 2 years" otherwise ("every 2 years" inline). */
export function frequencyText(
  t: TFunction, frequency: string, interval: number | undefined, base: string, inline = false,
): string {
  if (!interval || interval <= 1) return base
  return t(inline ? 'fork.recurringInterval.everyInline' : 'fork.recurringInterval.every', {
    count: interval,
    unit: t(`fork.recurringInterval.unit.${unitKey(frequency)}`, { count: interval }),
  })
}
