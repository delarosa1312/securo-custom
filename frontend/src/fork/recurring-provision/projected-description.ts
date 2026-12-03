// #99: a provision's projected occurrence counts what its month has left; the list says what was spent.
import type { TFunction } from 'i18next'

export function provisionDescription(
  description: string, used: number | null | undefined, t: TFunction, locale = 'en-US',
): string {
  if (used == null) return description
  const amount = new Intl.NumberFormat(locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(used)
  return t('fork.recurringProvision.listed', { description, amount })
}
