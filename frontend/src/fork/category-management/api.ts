import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'

import api from '@/lib/api'
import { invalidateCategoryQueries, invalidateFinancialQueries } from '@/lib/invalidate-queries'

import type { CategoryUsageItem, MergePreview, TagMigrationPreview } from './types'

const KEY = ['fork', 'category-management']

export function useUnusedCategories(enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, 'unused'],
    enabled,
    staleTime: 0,
    queryFn: async (): Promise<CategoryUsageItem[]> => {
      const { data } = await api.get('/categories/usage-overview', { params: { unused_only: true } })
      return data
    },
  })
}

export function useMergePreview(sourceId: string, targetId: string, archive: boolean) {
  return useQuery({
    queryKey: [...KEY, 'merge', sourceId, targetId, archive],
    enabled: !!sourceId && !!targetId,
    staleTime: 0,
    retry: false,
    queryFn: async (): Promise<MergePreview> => {
      const { data } = await api.get('/categories/merge-preview', {
        params: { source_id: sourceId, target_id: targetId, archive },
      })
      return data
    },
  })
}

export function useMerge() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (body: { source_id: string; target_id: string; archive: boolean }) => {
      const { data } = await api.post('/categories/merge', body)
      return data
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: KEY })
      invalidateCategoryQueries(queryClient)
      invalidateFinancialQueries(queryClient)
      queryClient.invalidateQueries({ queryKey: ['rules'] })
    },
  })
}

export function useTagMigrationPreview(enabled: boolean) {
  return useQuery({
    queryKey: [...KEY, 'tags'],
    enabled,
    staleTime: 0,
    queryFn: async (): Promise<TagMigrationPreview> => {
      const { data } = await api.get('/tags/migrate-imported/preview')
      return data
    },
  })
}

export function useTagMigration() {
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: async (transactionIds: string[]) => {
      const { data } = await api.post('/tags/migrate-imported', { transaction_ids: transactionIds })
      return data as { changed: number; skipped: number }
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: KEY })
      invalidateFinancialQueries(queryClient)
      queryClient.invalidateQueries({ queryKey: ['tags'] })
    },
  })
}
