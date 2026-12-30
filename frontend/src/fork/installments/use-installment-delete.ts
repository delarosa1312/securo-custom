// Fork F-007 (issue #10, Q25): deleting a parcel from a row menu (the ledger) asks which installments to delete; any
// other row is deleted as before. Upstream's transaction dialog asks by itself and hands its answer to `choose`. #44: a range where a parcel stays asks again (useScopeDeleteConfirm).
import { useState } from 'react'

import { isManualInstallmentSeriesRow } from '@/lib/installment-series'
import type { Transaction, TransactionApplyScope } from '@/types'

import { type ScopeDeleteConfirmProps, type ScopeDeleteRemove, useScopeDeleteConfirm } from './use-scope-delete-confirm'

export type DeleteScopeDialogProps = {
  open: boolean
  busy: boolean
  onChoose: (scope: TransactionApplyScope) => void
  onClose: () => void
  confirm: ScopeDeleteConfirmProps
}

export function useInstallmentDelete(
  remove: ScopeDeleteRemove,
  busy: boolean,
): {
  request: (tx: Transaction) => void
  choose: (id: string, scope: TransactionApplyScope) => Promise<void>
  dialogProps: DeleteScopeDialogProps
} {
  const [pendingId, setPendingId] = useState<string | null>(null)
  const scopeConfirm = useScopeDeleteConfirm(remove, busy)
  return {
    request: (tx) => (isManualInstallmentSeriesRow(tx) ? setPendingId(tx.id) : remove(tx.id, 'this')),
    choose: scopeConfirm.choose,
    dialogProps: {
      open: pendingId !== null,
      busy: busy || scopeConfirm.loading,
      onChoose: async (scope) => {
        if (pendingId) await scopeConfirm.choose(pendingId, scope)
        setPendingId(null)
      },
      onClose: () => setPendingId(null),
      confirm: scopeConfirm.confirmProps,
    },
  }
}
