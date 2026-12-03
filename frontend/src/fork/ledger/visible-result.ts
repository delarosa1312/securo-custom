import type { LedgerFigures } from './types'

/** Result of the lines the panel shows: received and transfers in, minus paid and transfers out. Display only. */
export function visibleResult(f: LedgerFigures): number {
  const n = (v: string) => Number(v) || 0
  return Math.round((n(f.income) + Math.abs(n(f.transfers_in)) - Math.abs(n(f.expense)) - Math.abs(n(f.transfers_out))) * 100) / 100
}

/** What the full net holds beyond the shown lines (kept out of reports, adjustments, internal moves). */
export function hiddenResult(f: LedgerFigures): number {
  return Math.round(((Number(f.net) || 0) - visibleResult(f)) * 100) / 100
}
