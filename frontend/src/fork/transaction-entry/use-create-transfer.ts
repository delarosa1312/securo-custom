import { useMutation, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'
import { transactions } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { invalidateFinancialQueries } from '@/lib/invalidate-queries'

/** Saves the Transfer tab of the transaction dialog the way the Transactions page saves its transfer form. */
export function useCreateTransfer({ onDone }: { onDone: () => void }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  return useMutation({
    mutationFn: transactions.createTransfer,
    onSuccess: () => {
      invalidateFinancialQueries(queryClient)
      toast.success(t('transactions.transferCreated'))
      onDone()
    },
    onError: (error) => toast.error(extractApiError(error)),
  })
}
