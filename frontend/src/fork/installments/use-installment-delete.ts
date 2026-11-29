// Fork F-007 (issue #10, Q25): deleting a parcel of a series asks which installments to delete; any other row is
// deleted as before.
import { useState } from 'react'

import { isManualInstallmentSeriesRow } from '@/lib/installment-series'
import type { Transaction, TransactionApplyScope } from '@/types'

export type DeleteScopeDialogProps = {
  open: boolean
  busy: boolean
  onChoose: (scope: TransactionApplyScope) => void
  onClose: () => void
}

export function useInstallmentDelete(
  remove: (id: string, applyTo: TransactionApplyScope) => void,
  busy: boolean,
): { request: (tx: Transaction) => void; dialogProps: DeleteScopeDialogProps } {
  const [pendingId, setPendingId] = useState<string | null>(null)
  return {
    request: (tx) => (isManualInstallmentSeriesRow(tx) ? setPendingId(tx.id) : remove(tx.id, 'this')),
    dialogProps: {
      open: pendingId !== null,
      busy,
      onChoose: (scope) => {
        if (pendingId) remove(pendingId, scope)
        setPendingId(null)
      },
      onClose: () => setPendingId(null),
    },
  }
}
