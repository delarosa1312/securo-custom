import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import api from '@/lib/api'
import { invalidateFinancialQueries } from '@/lib/invalidate-queries'

import type { Recognition } from './types'

export const recognitionKey = ['fork', 'installment-recognition']

export async function getRecognition(): Promise<Recognition> {
  const { data } = await api.get('/installments/recognition')
  return data
}

export async function applyRecognition(
  { ids, total, combine = false }: { ids: string[]; total: string; combine?: boolean },
): Promise<{ series_id: string }> {
  const { data } = await api.post('/installments/recognition/apply', { transaction_ids: ids, estimated_total: total, combine })
  return data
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
      invalidateFinancialQueries(queryClient)
    },
  })
}
