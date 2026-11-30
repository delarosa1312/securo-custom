// Fork #26: every parcel of one installment purchase, posted and pending, whatever their dates.
import { useQuery } from '@tanstack/react-query'

import { api } from '@/lib/api'
import type { PaginatedTransactions, Transaction } from '@/types'

// Under the "transactions" key, so every edit that refreshes the lists refreshes this one too.
export const installmentSeriesKey = (id: string) => ['transactions', 'installments-of', id] as const

export async function fetchInstallmentSeries(id: string): Promise<Transaction[]> {
  const { data } = await api.get<PaginatedTransactions>('/transactions', {
    params: { installments_of: id, limit: 500, sort_by: 'date', sort_dir: 'asc' },
  })
  return [...data.items].sort((a, b) => (a.installment_number ?? 0) - (b.installment_number ?? 0))
}

export function useInstallmentSeries(id: string | null) {
  return useQuery({
    queryKey: installmentSeriesKey(id ?? ''),
    queryFn: () => fetchInstallmentSeries(id as string),
    enabled: !!id,
  })
}

export type SeriesSummary = { posted: number; postedTotal: number; pending: number; pendingTotal: number; total: number }

export function summarize(rows: Transaction[]): SeriesSummary {
  const out = { posted: 0, postedTotal: 0, pending: 0, pendingTotal: 0, total: 0 }
  for (const row of rows) {
    const amount = Number(row.amount)
    out.total += amount
    if (row.status === 'posted') {
      out.posted += 1
      out.postedTotal += amount
    } else {
      out.pending += 1
      out.pendingTotal += amount
    }
  }
  return out
}

/** Whether a row is a parcel the list can open from (number and count known). */
export function isParcel(tx: Pick<Transaction, 'installment_number' | 'total_installments'>): boolean {
  return tx.installment_number != null && tx.total_installments != null
}
