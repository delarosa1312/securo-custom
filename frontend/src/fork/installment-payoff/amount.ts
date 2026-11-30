import { parseAmountInput } from '@/lib/format'

/** The typed amount as the server reads it ("1234.50"), read like the edit form reads it; null unless above zero
 * with at most two decimals. */
export function amountOrNull(text: string, locale: string): string | null {
  const value = parseAmountInput(text, locale)
  if (value == null || value <= 0 || Math.abs(value * 100 - Math.round(value * 100)) > 1e-6) return null
  return value.toFixed(2)
}
