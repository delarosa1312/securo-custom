/**
 * Sign colour for a money figure: positive green, negative red, zero neutral. The classes read the
 * `--amount-positive` / `--amount-negative` tokens (index.css), which derive from the theme's chart income and
 * expense colours and are shifted for contrast in light and dark, so every theme keeps working.
 */
export const AMOUNT_POSITIVE_CLASS = 'text-amount-positive'
export const AMOUNT_NEGATIVE_CLASS = 'text-amount-negative'

type AmountOptions = {
  /** A liability balance (credit card, loan) where a positive figure is money owed: red when positive. */
  owed?: boolean
  /** What zero and non-numbers get: defaults to no colour, so the surrounding text colour applies. */
  neutral?: string
}

export function amountClass(value: number | string | null | undefined, options: AmountOptions = {}): string {
  const n = typeof value === 'string' ? Number(value) : value
  if (n == null || !Number.isFinite(n) || n === 0) return options.neutral ?? ''
  const positive = options.owed ? n < 0 : n > 0
  return positive ? AMOUNT_POSITIVE_CLASS : AMOUNT_NEGATIVE_CLASS
}
