import { useQuery } from '@tanstack/react-query'

import api from '@/lib/api'

export type ProjectionRates = {
  date: string
  primary_currency: string
  rates: { currency: string; rate: number }[]
}

/** Today's rate of each foreign currency in view, the one future amounts use (#20). Empty: nothing to show. */
export async function projectionRates(accountIds?: string[]): Promise<ProjectionRates> {
  const filtered = !!accountIds
  const { data } = await api.get('/fx-rates/projection-rates', {
    params: filtered ? { account_ids: accountIds } : {},
    ...(filtered ? { paramsSerializer: { indexes: null as null } } : {}),
  })
  return data
}

export function useProjectionRates(accountIds?: string[], enabled = true) {
  return useQuery({
    queryKey: ['fork', 'projection-rates', accountIds ?? null],
    queryFn: () => projectionRates(accountIds),
    enabled,
    staleTime: 5 * 60 * 1000,
  })
}
