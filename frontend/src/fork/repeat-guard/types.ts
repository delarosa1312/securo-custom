// Fork #53 (D-020): the rows `app/fork/repeat_guard.py` lists for a new transaction.
export interface RecordedRow {
  id: string
  date: string
  description: string
  amount: number
  currency: string
  status: string
}

export interface RepeatFields {
  already_recorded?: RecordedRow[]
  similar_recorded?: RecordedRow[]
}
