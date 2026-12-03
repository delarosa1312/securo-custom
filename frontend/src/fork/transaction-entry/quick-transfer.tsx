import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'
import { TransferDialog } from '@/components/transfer-dialog'
import { accounts as accountsApi, transactions } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { invalidateFinancialQueries } from '@/lib/invalidate-queries'

/** The transfer form reachable from the global create action, saving the same way the Transactions page does. */
export default function QuickTransfer({ open, onClose }: { open: boolean; onClose: () => void }) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const { data: accountsList } = useQuery({
    queryKey: ['accounts'],
    queryFn: () => accountsApi.list(),
    enabled: open,
  })
  const mutation = useMutation({
    mutationFn: transactions.createTransfer,
    onSuccess: () => {
      invalidateFinancialQueries(queryClient)
      onClose()
      toast.success(t('transactions.transferCreated'))
    },
    onError: (error) => toast.error(extractApiError(error)),
  })
  return (
    <TransferDialog
      open={open}
      onClose={onClose}
      accounts={(accountsList ?? []).filter(a => !a.is_closed)}
      onSave={(data) => mutation.mutate(data)}
      loading={mutation.isPending}
    />
  )
}
