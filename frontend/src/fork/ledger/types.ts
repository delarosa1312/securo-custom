import type { Transaction } from '@/types'

/** Fork #97: `GET /api/transactions/ledger`. Money comes as strings (Decimal), in `currency`. */
export type LedgerState =
  | 'confirmed'
  | 'pending_future'
  | 'pending_overdue'
  | 'projected_recurring'
  | 'overdue_occurrence'
  | 'skipped'
  | 'invoice_expected'
  | 'adjustment'

export interface LedgerFigures {
  opening: string
  income: string
  expense: string
  transfers_in: string
  transfers_out: string
  transfers_internal: string
  other: string
  adjustment: string
  net: string
  closing: string
}

export interface LedgerAccount {
  account_id: string
  name: string
  type: string
  currency: string
  confirmed: string
  opening_projected: string
  closing_projected: string
}

export interface LedgerRow {
  key: string
  kind: 'transaction' | 'occurrence' | 'invoice' | 'adjustment'
  state: LedgerState
  date: string
  due_date: string | null
  counts_from: string | null
  description: string
  account_id: string | null
  account_name: string | null
  category_id: string | null
  category_name: string | null
  type: 'debit' | 'credit'
  amount: string
  currency: string
  effect: string
  confirmed_effect: string
  running_projected: string
  running_confirmed: string
  direction: 'in' | 'out' | 'internal' | null
  counterpart: { account_id: string; account_name: string } | null
  recurring_id: string | null
  nominal_date: string | null
  transaction_id: string | null
  installment_number: number | null
  total_installments: number | null
  invoice_id: string | null
  invoice_number: string | null
  is_ignored: boolean
  transaction: Transaction | null
  provision_used?: string | null // #99
}

export interface LedgerResponse {
  from_date: string
  to_date: string
  today: string
  currency: string
  account_ids: string[] | null
  confirmed: LedgerFigures
  projected: LedgerFigures
  accounts: LedgerAccount[]
  unassigned_projected: string
  rows: LedgerRow[]
  total_rows: number
  hidden_rows: number
  next_cursor: string | null
  order: 'asc' | 'desc'
}

/** What the ledger shows on top of the page's own filters (L6). */
export interface LedgerOptions {
  show: 'all' | 'confirmed' | 'pending' | 'projected' | 'overdue'
  recurring: boolean | null
  installments: boolean | null
  transfers: 'in' | 'out' | 'internal' | null
}

export interface LedgerParams {
  from: string
  to: string
  account_ids?: string[]
  q?: string
  category_ids?: string[]
  tags?: string[]
  payee_id?: string
  type?: 'debit' | 'credit' | 'transfer'
  status?: 'posted' | 'pending' | 'projected'
  states?: LedgerState[]
  recurring?: boolean
  installments?: boolean
  transfers?: ('in' | 'out' | 'internal')[]
  min_amount?: number
  max_amount?: number
  order?: 'asc' | 'desc'
  cursor?: string
  limit?: number
}
