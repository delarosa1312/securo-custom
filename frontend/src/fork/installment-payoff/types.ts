// Fork #27: the payoff preview (backend app/fork/installment_payoff.py `describe`).
import type { DeletionRow } from '@/fork/transaction-delete/types'

export interface PayOffBody {
  paid_on?: string
  amount?: string
  transaction_ids?: string[]
  preview?: boolean
}

export interface PayOffPreview {
  kind: 'pay_off_installments'
  payment: DeletionRow & { was: { date: string; amount: number; status: string } }
  default_amount: number
  removed: DeletionRow[]
  kept?: DeletionRow[]
  series_after: { parcels: number; total: number; reads: string; numbers?: number[] }
  apply_body?: { paid_on: string; amount: number | string; transaction_ids: string[] }
  applied?: boolean
}
