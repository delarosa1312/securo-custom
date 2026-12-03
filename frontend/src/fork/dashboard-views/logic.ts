// Fork #98: the control-center widgets' pure parts (tested on their own).
import { monthRange } from '@/lib/month-utils'
import type { CategoryLine, Direction, FlowDay, FlowFigures, MonthFlow, Upcoming, UpcomingItem, UpcomingTotals } from './api'

export const BILL_ROWS = 6

/** Where "See all" goes: the Transactions list filtered to the month's pending rows of that side. */
export function seeAllLink(direction: Direction, month: string) {
  const { from, to } = monthRange(month)
  const type = direction === 'payable' ? 'debit' : 'credit'
  return `/transactions?status=pending&type=${type}&from=${from}&to=${to}`
}

export interface Point {
  date: string
  day: number
  confirmed: number | null
  projected: number | null
  source: FlowDay
}

/** Two series meeting at today, so the line is solid to today and dashed after. */
export function chartPoints(flow: MonthFlow): Point[] {
  return flow.days.map((d) => ({
    date: d.date,
    day: Number(d.date.slice(8, 10)),
    confirmed: d.projected ? null : d.balance,
    projected: d.projected || d.date === flow.today ? d.balance : null,
    source: d,
  }))
}

export type ResultLine = { key: string; confirmed: number | null; projected: number; strong?: boolean; hideZero?: boolean }

export function resultLines(d: MonthFlow): ResultLine[] {
  const pick = (k: keyof FlowFigures, hideZero = false): ResultLine => ({ key: k, confirmed: d.confirmed[k], projected: d.projected[k], hideZero })
  return [
    { key: 'opening', confirmed: d.opening, projected: d.opening },
    pick('income'),
    pick('expenses'),
    { ...pick('net'), strong: true },
    pick('transfers_in', true),
    pick('transfers_out', true),
    pick('other', true),
    { key: 'fx_adjustment', confirmed: null, projected: d.fx_adjustment, hideZero: true },
    { key: 'closing', confirmed: d.confirmed_balance, projected: d.closing, strong: true },
  ].filter((line) => !line.hideZero || line.projected !== 0 || (line.confirmed ?? 0) !== 0)
}

export interface ResultBar { key: 'income' | 'expenses' | 'net'; confirmed: number; projected: number; color: string }

/** Income and expenses as magnitudes next to the net, each confirmed and projected (the results chart). */
export function resultBars(d: MonthFlow): ResultBar[] {
  return [
    { key: 'income', confirmed: d.confirmed.income, projected: d.projected.income, color: 'var(--color-emerald-600, #059669)' },
    { key: 'expenses', confirmed: d.confirmed.expenses, projected: d.projected.expenses, color: 'var(--color-rose-500, #f43f5e)' },
    { key: 'net', confirmed: d.confirmed.net, projected: d.projected.net, color: 'var(--color-primary)' },
  ]
}

export interface CategorySlice { key: string; name: string; color: string | null; value: number }

/** The donut's slices: the five largest categories by the chosen basis, the rest as one. */
export function categorySlices(lines: CategoryLine[], basis: 'confirmed' | 'projected', otherName: string, keep = 5): CategorySlice[] {
  const ranked = lines.filter((l) => l[basis] > 0).sort((a, b) => b[basis] - a[basis])
  const slices = ranked.slice(0, keep).map((l) => ({ key: l.category_id ?? 'none', name: l.name ?? otherName, color: l.color, value: l[basis] }))
  const rest = ranked.slice(keep).reduce((sum, l) => sum + l[basis], 0)
  return rest > 0 ? [...slices, { key: 'other', name: otherName, color: null, value: rest }] : slices
}

export const ROLLING_DAYS = 30

function addDays(iso: string, days: number) {
  const d = new Date(`${iso}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + days)
  return d.toISOString().slice(0, 10)
}

const emptyTotals = (): UpcomingTotals => ({ total: 0, overdue: 0, count: 0, by_bucket: {} })

/**
 * A rolling window (overdue plus the next `days`) built from the month responses it spans, with the totals the
 * server gives a month: only rows that count, a card bill never, amounts in the primary currency.
 */
export function rollingUpcoming(parts: Upcoming[], days = ROLLING_DAYS): Upcoming {
  const first = parts[0]
  const end = addDays(first.today, days)
  const items = parts
    .flatMap((p) => p.items)
    .filter((i) => i.overdue || i.date <= end)
    .sort((a, b) => a.date.localeCompare(b.date) || a.description.localeCompare(b.description))
  const payables = emptyTotals()
  const receivables = emptyTotals()
  let internal = 0
  for (const item of items) {
    if (item.kind === 'card_bill') continue
    const shown = item.amount_primary ?? 0
    if (!item.counts) {
      if (item.transfer === 'internal' && item.direction === 'payable') internal += shown
      continue
    }
    const totals = item.direction === 'payable' ? payables : receivables
    totals.total += shown
    totals.count += 1
    totals.by_bucket[item.bucket] = (totals.by_bucket[item.bucket] ?? 0) + shown
    if (item.overdue) totals.overdue += shown
  }
  return {
    ...first,
    start: first.today,
    end,
    payables,
    receivables,
    net: receivables.total - payables.total,
    internal_transfers: internal,
    unconverted_currencies: [...new Set(parts.flatMap((p) => p.unconverted_currencies))].sort(),
    fx_adjustment: 0, // not recomputed over a window; the widget does not show it
    // Rows the server had beyond the ones it listed (it lists up to the limit asked), still counted as more.
    item_count: items.length + parts.reduce((n, p) => n + Math.max(0, p.item_count - p.items.length), 0),
    items,
  }
}

/** Only the items of one side, or all of them. */
export function itemsOf(items: UpcomingItem[], direction: 'payable' | 'receivable' | 'both') {
  return direction === 'both' ? items : items.filter((i) => i.direction === direction)
}
