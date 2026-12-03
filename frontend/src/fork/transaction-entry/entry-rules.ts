// #117: the small rules of the transaction dialog, apart from the screen so they can be tested alone.

/** A row dated after today is pending until the person says otherwise; any other date starts as posted. */
export function defaultStatusFor(date: string, today: string): 'posted' | 'pending' {
  return date > today ? 'pending' : 'posted'
}

/**
 * The currency a new transaction takes when the account changes: the account's own, unless the person chose a
 * currency on purpose (then it stays), and never for a row that already exists (its money is not rewritten).
 */
export function currencyAfterAccountChange(args: {
  creating: boolean
  deliberate: boolean
  current: string
  accountCurrency: string | undefined
}): string {
  if (!args.creating || args.deliberate || !args.accountCurrency) return args.current
  return args.accountCurrency
}

/** One string of what the person has entered, to tell whether closing would lose something. */
export function formSnapshot(values: Record<string, unknown>): string {
  return JSON.stringify(values)
}
