// Fork #44 (D-020): "This and future" and "All installments" delete the parcels still to come only. Before the
// delete, the preview says which go; when a parcel of the range stays, a second dialog lists both and asks again.
import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { api } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import type { DeletionPreview } from '@/fork/transaction-delete/types'
import type { TransactionApplyScope } from '@/types'

// The backend's refusal when the range holds no parcel still to come (installment_lifecycle.NOTHING_STILL_TO_COME).
const NOTHING_STILL_TO_COME = 'No installment still to come'

export type ScopeDeleteRemove = (id: string, scope: TransactionApplyScope, deletedCount?: number) => void

export type ScopeDeleteConfirmProps = {
  preview: DeletionPreview | null
  busy: boolean
  onConfirm: () => void
  onClose: () => void
}

/** The parcels a scope delete takes; a transfer leg that goes with one is not an installment. */
export function deletedParcels(preview: DeletionPreview): number {
  return preview.deleted.filter((row) => row.parcel).length || preview.deleted.length
}

function refusalText(error: unknown, t: (key: string) => string): string {
  const detail = (error as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail
  return typeof detail === 'string' && detail.startsWith(NOTHING_STILL_TO_COME)
    ? t('fork.scopeDelete.nothingToCome')
    : extractApiError(error)
}

export function useScopeDeleteConfirm(remove: ScopeDeleteRemove, busy: boolean) {
  const { t } = useTranslation()
  const [pending, setPending] = useState<{ id: string; scope: TransactionApplyScope; preview: DeletionPreview } | null>(
    null,
  )
  const [loading, setLoading] = useState(false)

  const choose = async (id: string, scope: TransactionApplyScope): Promise<void> => {
    if (scope === 'this') {
      remove(id, 'this')
      return
    }
    setLoading(true)
    try {
      const { data } = await api.get<DeletionPreview>(`/transactions/${id}/delete-scope`, { params: { apply_to: scope } })
      if (data.kept?.length) setPending({ id, scope, preview: data })
      else remove(id, scope, deletedParcels(data))
    } catch (error) {
      toast.error(refusalText(error, t))
    } finally {
      setLoading(false)
    }
  }

  const confirmProps: ScopeDeleteConfirmProps = {
    preview: pending?.preview ?? null,
    busy,
    onConfirm: () => {
      if (pending) remove(pending.id, pending.scope, deletedParcels(pending.preview))
      setPending(null)
    },
    onClose: () => setPending(null),
  }
  return { choose, loading, confirmProps }
}
