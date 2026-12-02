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

export type SeriesSummary = {
  posted: number; postedTotal: number
  // Pending parcels dated today or earlier (#86): the bill may already hold them, unlike the ones still to come.
  due: number; dueTotal: number
  ahead: number; aheadTotal: number
  total: number
}

export function summarize(rows: Transaction[], today: string): SeriesSummary {
  const out = { posted: 0, postedTotal: 0, due: 0, dueTotal: 0, ahead: 0, aheadTotal: 0, total: 0 }
  for (const row of rows) {
    const amount = Number(row.amount)
    out.total += amount
    if (row.status === 'posted') {
      out.posted += 1
      out.postedTotal += amount
    } else if (row.date <= today) {
      out.due += 1
      out.dueTotal += amount
    } else {
      out.ahead += 1
      out.aheadTotal += amount
    }
  }
  return out
}
