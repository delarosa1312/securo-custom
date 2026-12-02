import { isManualInstallmentSeriesRow } from '@/lib/installment-series'
import type { Transaction } from '@/types'

type Parcel = Pick<
  Transaction,
  'installment_series_id' | 'installment_number' | 'total_installments' | 'status' | 'date' | 'source'
>

/** Fork #27 (Q43): a pending parcel of a purchase made in Securo, not marked paid. The server decides; this only keeps
 * the action off rows it would refuse. */
export function mayPayOff(tx: Parcel | null | undefined, isPaid: boolean): tx is Parcel {
  return !!tx && isManualInstallmentSeriesRow(tx) && tx.source !== 'sync' && tx.status === 'pending' && !isPaid
}

/** Q46: and still to come, dated after today. */
export function canPayOff(tx: Parcel | null | undefined, isPaid: boolean, today: string): boolean {
  return mayPayOff(tx, isPaid) && tx.date > today
}
