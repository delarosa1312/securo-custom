// Fork #98 (D-037): the dashboard control center's reads. Every figure comes from the server.
import api from '@/lib/api'

export type BalanceGroup = 'available' | 'reserved' | 'other'

export interface AccountBalanceRow {
  id: string
  name: string
  display_name: string | null
  type: string
  currency: string
  group: BalanceGroup
  include_in_available: boolean
  connected: boolean
  confirmed: number
  pending: number
  scheduled: number
  projected: number
  confirmed_primary: number
  projected_primary: number
  fx_fallback: boolean
}

export interface BalanceFigure {
  confirmed: number
  projected: number
}

export interface AccountBalances {
  month: string
  currency: string
  confirmed_on: string
  confirmed_kind: 'today' | 'closed'
  projected_on: string
  has_projection: boolean
  accounts: AccountBalanceRow[]
  totals: {
    confirmed: number
    projected: number
    available: BalanceFigure
    reserved: BalanceFigure
    other: BalanceFigure
    open_invoices: number
    unassigned: number
    assets: number
    fx_fallback: boolean
  }
}

export type Direction = 'payable' | 'receivable'
export type Bucket = 'overdue' | 'today' | 'tomorrow' | 'next_7_days' | 'later'

export interface UpcomingItem {
  kind: string
  date: string
  description: string
  amount: number
  currency: string
  amount_primary: number | null
  direction: Direction
  transfer: 'in' | 'out' | 'internal' | null
  counts: boolean
  overdue: boolean
  bucket: Bucket
  id: string | null
  recurring_id: string | null
  account_id: string | null
  account_name: string | null
  counterpart_account_id: string | null
  counterpart_account_name: string | null
  category_id: string | null
  category_name: string | null
  category_icon: string | null
  category_color: string | null
  status: string | null
  frequency: string | null
  installment_number: number | null
  total_installments: number | null
  invoice_id: string | null
  provision_used?: number | null // #99
}

export interface UpcomingTotals {
  total: number
  overdue: number
  count: number
  by_bucket: Partial<Record<Bucket, number>>
}

export interface Upcoming {
  month: string
  currency: string
  start: string
  end: string
  today: string
  payables: UpcomingTotals
  receivables: UpcomingTotals
  net: number
  internal_transfers: number
  fx_adjustment: number
  unconverted_currencies: string[]
  item_count: number
  items: UpcomingItem[]
}

export interface FlowFigures {
  income: number
  expenses: number
  net: number
  transfers_in: number
  transfers_out: number
  internal_transfers: number
  other: number
}

export interface FlowMovement {
  description: string
  amount: number
  kind: string
  transfer: 'in' | 'out' | 'internal' | null
  account_name: string | null
  id: string | null
  recurring_id: string | null
}

export interface FlowDay {
  date: string
  balance: number
  projected: boolean
  income: number
  expenses: number
  transfers_in: number
  transfers_out: number
  movements: FlowMovement[]
}

export interface MonthFlow {
  month: string
  currency: string
  today: string
  opening: number
  closing: number
  confirmed_balance: number
  confirmed_on: string
  confirmed: FlowFigures
  projected: FlowFigures
  fx_adjustment: number
  lowest: FlowDay | null
  first_negative: string | null
  days: FlowDay[]
  unconverted_currencies?: string[] // #152
}

export interface CategoryLine {
  category_id: string | null
  name: string | null
  icon: string | null
  color: string | null
  confirmed: number
  projected: number
}

export interface CategoryBreakdown {
  month: string
  currency: string
  income: CategoryLine[]
  expenses: CategoryLine[]
  income_total: BalanceFigure
  expenses_total: BalanceFigure
  unconverted_currencies?: string[] // #152
}

/** The selection as the routes take it: omitted for every account, `none` for an empty one. */
export interface Selection {
  month: string // YYYY-MM
  accountIds: string[] | undefined
  none: boolean
}

function params(selection: Selection, extra: Record<string, unknown> = {}) {
  return {
    params: {
      month: `${selection.month}-01`,
      ...(selection.none ? { none: true } : {}),
      ...(!selection.none && selection.accountIds?.length ? { account_ids: selection.accountIds } : {}),
      ...extra,
    },
    paramsSerializer: { indexes: null as null },
  }
}

export const dashboardViews = {
  accountBalances: async (selection: Selection): Promise<AccountBalances> =>
    (await api.get('/dashboard/account-balances', params(selection))).data,
  upcoming: async (selection: Selection, direction: Direction | undefined, limit: number): Promise<Upcoming> =>
    (await api.get('/dashboard/upcoming', params(selection, { ...(direction ? { direction } : {}), limit }))).data,
  monthFlow: async (selection: Selection): Promise<MonthFlow> =>
    (await api.get('/dashboard/month-flow', params(selection))).data,
  categories: async (selection: Selection): Promise<CategoryBreakdown> =>
    (await api.get('/dashboard/categories', params(selection))).data,
}
