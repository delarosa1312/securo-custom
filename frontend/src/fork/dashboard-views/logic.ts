// Fork #98: the control-center widgets' pure parts (tested on their own).
import { monthRange } from '@/lib/month-utils'
import type { Direction, FlowDay, FlowFigures, MonthFlow } from './api'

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
