import { useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { extractApiError } from '@/lib/api-errors'

import { getTransactionExclusion, setTransactionExclusion } from './api'

export interface ForecastExclusionState {
  checked: boolean
  setChecked: (value: boolean) => void
  /** Saves the mark with the transaction dialog; does nothing when unchanged. */
  commit: () => void
}

/** Fork F-003: the transaction dialog's "Leave out of forecasts" mark, saved with the dialog. */
export function useForecastExclusion(transactionId: string | undefined): ForecastExclusionState {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const saved = useQuery({
    queryKey: ['fork', 'forecast-exclusion', transactionId],
    queryFn: () => getTransactionExclusion(transactionId as string),
    enabled: !!transactionId,
  })
  const [edited, setEdited] = useState<{ id: string | undefined; value: boolean } | null>(null)
  const current = saved.data ?? false
  const checked = edited && edited.id === transactionId ? edited.value : current
  return {
    checked,
    setChecked: (value) => setEdited({ id: transactionId, value }),
    commit: () => {
      if (!transactionId || saved.data === undefined || checked === current) return
      setTransactionExclusion(transactionId, checked)
        .then(() => {
          queryClient.invalidateQueries({ queryKey: ['fork'] })
          queryClient.invalidateQueries({ queryKey: ['reports'] })
        })
        .catch((err) => toast.error(extractApiError(err, t('common.error'))))
    },
  }
}
