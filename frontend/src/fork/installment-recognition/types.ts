/** #28: the installment recognition preview, as `GET /api/installments/recognition` returns it. */
export type RecognizedParcel = {
  id: string
  date: string
  description: string
  amount: string
  status: string
  source: string
  installment_number: number
  marker: 'description' | 'note' | 'bare'
}

export type Duplicate = {
  id: string
  installment_number: number
  existing_id: string
  existing_date: string
  existing_description: string
}

/** #86: another candidate of the same purchase, and the purchase as one series if the two are combined. */
export type CombineOffer = {
  description: string
  numbers: number[]
  others_amount: string
  recorded_numbers: number[]
  recorded_amount: string
  missing_before_last: number[]
  remaining_count: number
  remaining_amount: string
  estimated_total: string
  total_is_estimate: boolean
  apply_body: { transaction_ids: string[]; combine: true }
}

export type Candidate = {
  account_id: string
  account: string | null
  description: string
  type: string
  currency: string
  total_installments: number
  recorded_count: number
  recorded_numbers: number[]
  recorded_amount: string
  first_number: number
  last_number: number
  missing_before_last: number[]
  remaining_count: number
  parcel_amount: string
  remaining_amount: string
  last_expected: string
  estimated_total: string
  total_is_estimate: boolean
  numbers: number[]
  parcels: RecognizedParcel[]
  extends_series_id: string | null
  extends_numbers: (number | null)[]
  twin: boolean
  duplicates: Duplicate[]
  refusal: string | null
  apply_body: { transaction_ids: string[] } | null
  combine_with: CombineOffer[]
}

export type RecognizedSeries = {
  series_id: string
  account: string | null
  description: string
  currency: string
  total_installments: number | null
  installment_total_amount: string | null
  total_is_estimate: boolean
  recorded_count: number
  numbers: (number | null)[]
  can_undo: boolean
  last_number: number
  remaining_count: number
  remaining_amount: string
  recognized_at: string | null
}

export type Recognition = {
  candidates: Candidate[]
  recognized: RecognizedSeries[]
  apply_endpoint: string
  as_of: string
}
