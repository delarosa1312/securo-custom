import type { TFunction } from 'i18next'

/** Fork #88: the backend's limit (migration f006). */
export const MAX_INTERVAL = 24

const UNITS: Record<string, string> = {
  weekly: 'week', biweekly: 'twoWeeks', monthly: 'month', quarterly: 'quarter', semiannual: 'halfYear', yearly: 'year',
}

/** Upstream's frequencies that already span several periods, as their single period and how many. */
const MULTI_PERIOD: Record<string, [string, number]> = {
  fourweekly: ['weekly', 4], biennial: ['yearly', 2], triennial: ['yearly', 3],
}

/** Those take no "repeat every": the form offers the single period instead. */
export function isMultiPeriod(frequency: string): boolean {
  return frequency in MULTI_PERIOD
}

export function unitKey(frequency: string): string {
  return UNITS[frequency] ?? 'month'
}

/** The list's frequency label: upstream's for every period, "Every 2 years" otherwise ("every 2 years" inline). */
export function frequencyText(
  t: TFunction, frequency: string, interval: number | undefined, base: string, inline = false,
): string {
  if (!interval || interval <= 1) return base
  const [period, periods] = MULTI_PERIOD[frequency] ?? [frequency, 1]
  const count = interval * periods
  return t(inline ? 'fork.recurringInterval.everyInline' : 'fork.recurringInterval.every', {
    count,
    unit: t(`fork.recurringInterval.unit.${unitKey(period)}`, { count }),
  })
}
