// Fork #33: the preview the delete tools return (backend app/fork/transaction_delete_actions.py `describe`).
export interface DeletionRow {
  id: string
  date: string
  description: string
  amount: number
  currency: string
  type: string
  status: string
  account?: string | null
  parcel?: string
  warnings?: string[]
  warning_codes?: string[]
  note?: string
  note_code?: 'paid' | 'past_dated' | 'posted'
}

export interface DeletionPreview {
  kind: 'delete_transaction' | 'cancel_installments' | 'delete_scope'
  deleted: DeletionRow[]
  kept?: DeletionRow[]
  series_after?: { parcels: number; total: number; reads: string; numbers?: number[] }[]
  amount_cancelled?: number
  apply_endpoint?: string
  apply_body?: { transaction_ids?: string[] }
}
