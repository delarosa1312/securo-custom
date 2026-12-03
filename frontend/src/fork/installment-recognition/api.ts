import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import api from '@/lib/api'
import { invalidateFinancialQueries } from '@/lib/invalidate-queries'

import type { Recognition, SettlementEntry } from './types'

export const recognitionKey = ['fork', 'installment-recognition']

export async function getRecognition(): Promise<Recognition> {
  const { data } = await api.get('/installments/recognition')
  return data
}

export type ApplyOptions = { ids: string[]; total: string; combine?: boolean; crossAccount?: boolean; purchaseTotal?: string }

export async function applyRecognition(
  { ids, total, combine = false, crossAccount = false, purchaseTotal }: ApplyOptions,
): Promise<{ series_id: string }> {
  const { data } = await api.post('/installments/recognition/apply', {
    transaction_ids: ids,
    estimated_total: total,
    combine,
    ...(crossAccount ? { cross_account: true } : {}),
    ...(purchaseTotal ? { purchase_total: purchaseTotal } : {}),
  })
  return data
}

export const settlementKey = ['fork', 'installment-settlement']

export async function getSettlement(): Promise<SettlementEntry[]> {
  const { data } = await api.get('/installments/settlement')
  return data
}

export async function settleSeries({ seriesId, purchaseTotal }: { seriesId: string; purchaseTotal?: string }) {
  const { data } = await api.post(`/installments/recognition/${seriesId}/settle`, purchaseTotal ? { purchase_total: purchaseTotal } : {})
  return data
}

export async function unsettleSeries(seriesId: string) {
  const { data } = await api.post(`/installments/recognition/${seriesId}/unsettle`)
  return data
}

export async function cancelStale({ seriesId, ids }: { seriesId: string; ids: string[] }) {
  const { data } = await api.post(`/installments/recognition/${seriesId}/cancel-stale`, { transaction_ids: ids })
  return data
}

export function useSettlement(enabled: boolean) {
  return useQuery({ queryKey: settlementKey, queryFn: getSettlement, enabled })
}

export async function undoRecognition(seriesId: string): Promise<{ transaction_ids: string[] }> {
  const { data } = await api.post(`/installments/recognition/${seriesId}/undo`)
  return data
}

export function useRecognition(enabled: boolean) {
  return useQuery({ queryKey: recognitionKey, queryFn: getRecognition, enabled })
}

/** Apply and undo change transaction rows: the preview and every financial view read them again. */
export function useRecognitionWrite<T, R>(write: (value: T) => Promise<R>) {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: write,
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: recognitionKey })
      queryClient.invalidateQueries({ queryKey: settlementKey })
      invalidateFinancialQueries(queryClient)
    },
  })
}
