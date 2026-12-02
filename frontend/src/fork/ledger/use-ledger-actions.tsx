import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { recurring as recurringApi, transactions as transactionsApi } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import type { Transaction, TransactionEditPayload } from '@/types'
import { recurringLifecycle } from '@/fork/recurring-lifecycle/api'
import type { LifecycleRecurring } from '@/fork/recurring-lifecycle/edit-scope'
import { useRefreshAfterLifecycle } from '@/fork/recurring-lifecycle/format'
import { useLifecycleActions } from '@/fork/recurring-lifecycle/lifecycle-actions'
import { LinkOccurrenceDialog, RecordOccurrenceDialog, type OccurrenceTarget } from '@/fork/recurring-lifecycle/occurrence-dialogs'

import type { LedgerAction } from './actions'
import { ChangeScheduleDialog, ConfirmPaidDialog, DeleteDialog } from './ledger-actions'
import type { LedgerRow } from './types'

/** The page's own transaction dialog and delete flow, which the ledger reuses. */
export interface PageHandlers {
  onOpenTransaction: (tx: Transaction) => void
  onDraft: (draft: TransactionEditPayload) => void
  onDelete: (tx: Transaction) => void
}

/** Every dialog the ledger's rows open, and the handler that opens them. */
export function useLedgerActions({ canWrite, today, page }: { canWrite: boolean; today: string; page: PageHandlers }) {
  const { t } = useTranslation()
  const refresh = useRefreshAfterLifecycle()
  const [confirming, setConfirming] = useState<LedgerRow | null>(null)
  const [deleting, setDeleting] = useState<LedgerRow | null>(null)
  const [recording, setRecording] = useState<OccurrenceTarget | null>(null)
  const [linking, setLinking] = useState<OccurrenceTarget | null>(null)
  const [changing, setChanging] = useState<LifecycleRecurring | null>(null)
  const { data: schedules = [] } = useQuery({ queryKey: ['recurring'], queryFn: recurringApi.list })
  const lifecycle = useLifecycleActions({
    canWrite,
    schedules: schedules as LifecycleRecurring[],
    onEdit: setChanging,
    onEditDone: () => setChanging(null),
  })
  const occurrence = useMutation({
    mutationFn: ({ row, undo }: { row: LedgerRow; undo: boolean }) =>
      (undo ? recurringLifecycle.unskip : recurringLifecycle.skip)(row.recurring_id ?? '', row.nominal_date ?? row.date),
    onSuccess: (_, { undo }) => {
      refresh()
      toast.success(t(undo ? 'fork.ledger.unskipped' : 'fork.recurringLifecycle.occurrences.skipped'))
    },
    onError: (err) => toast.error(extractApiError(err, t('common.error'))),
  })

  const schedule = (row: LedgerRow) => schedules.find((rt) => rt.id === row.recurring_id) as LifecycleRecurring | undefined
  const target = (row: LedgerRow): OccurrenceTarget => {
    const rt = schedule(row)
    return {
      schedule: rt ?? {
        id: row.recurring_id ?? '',
        description: row.description,
        currency: row.currency,
        type: row.type,
        destination_account_id: null,
        destination_amount: null,
      },
      nominalDate: row.nominal_date ?? row.date,
      date: row.due_date ?? row.date,
      amount: rt?.amount ?? row.amount,
      destinationAmount: rt?.destination_amount ?? null,
    }
  }

  const handle = async (row: LedgerRow, action: LedgerAction) => {
    const tx = row.transaction
    if (action === 'confirm') setConfirming(row)
    else if ((action === 'open' || action === 'installments') && tx) page.onOpenTransaction(tx)
    else if (action === 'delete') setDeleting(row)
    else if (action === 'refund' && tx) {
      page.onDraft({
        description: t('fork.ledger.refundOf', { description: tx.description }),
        amount: tx.amount,
        currency: tx.currency,
        type: 'credit',
        date: today,
        account_id: tx.account_id,
        category_id: tx.category_id,
        payee_id: tx.payee_id,
        payee: tx.payee,
        payee_name: tx.payee_name,
        notes: null,
      } as TransactionEditPayload)
    } else if (action === 'counterpart' && tx) {
      try {
        const other = await transactionsApi.transferPair(tx.id)
        if (other) page.onOpenTransaction(other)
      } catch (err) {
        toast.error(extractApiError(err, t('common.error')))
      }
    } else if (action === 'record') setRecording(target(row))
    else if (action === 'link') setLinking(target(row))
    else if (action === 'skip' || action === 'unskip') occurrence.mutate({ row, undo: action === 'unskip' })
    else if (action === 'changeFrom' || action === 'end') {
      const rt = schedule(row)
      if (!rt) return
      // "From here": the change and the end start at this occurrence unless the user picks another date.
      const here = { ...rt, next_occurrence: row.nominal_date ?? rt.next_occurrence } as LifecycleRecurring
      if (action === 'changeFrom') setChanging(here)
      else lifecycle.handle(here, 'end')
    }
  }

  const dialogs = (
    <>
      <ConfirmPaidDialog row={confirming} today={today} onClose={() => setConfirming(null)} />
      <DeleteDialog row={deleting} onClose={() => setDeleting(null)} onDelete={page.onDelete} />
      <RecordOccurrenceDialog target={recording} edit={false} onClose={() => setRecording(null)} />
      <LinkOccurrenceDialog target={linking} onClose={() => setLinking(null)} />
      <ChangeScheduleDialog schedule={changing} onClose={() => setChanging(null)} askScope={lifecycle.askScope} />
      {lifecycle.dialogs}
    </>
  )
  return { handle, dialogs }
}
