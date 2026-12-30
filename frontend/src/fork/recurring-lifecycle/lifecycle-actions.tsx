import { useState } from 'react'
import { useMutation } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { recurring as recurringApi } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import type { RecurringTransaction } from '@/types'

import { ChangeFromDialog } from './change-from-dialog'
import { planEdit, type EditPlan, type LifecycleRecurring } from './edit-scope'
import { useRefreshAfterLifecycle } from './format'
import type { RowAction } from './list-parts'
import { LinkOccurrenceDialog, OccurrencesDialog, RecordOccurrenceDialog, type OccurrenceTarget } from './occurrence-dialogs'
import { SeriesActionDialog, type SeriesAction } from './series-dialogs'
import { seriesParts } from './tabs'

/**
 * Fork F-005: what the Recurring page's row menu opens. The page keeps its own edit form and price
 * history; everything else (occurrences, pause, end, delete, restore, from-when) lives here.
 */
export function useLifecycleActions({
  canWrite,
  schedules = [],
  onEdit,
  onDuplicate,
  onEditDone,
}: {
  canWrite: boolean
  /** Every schedule the page knows, earlier parts of a split series included (#23). */
  schedules?: LifecycleRecurring[]
  onEdit: (rt: LifecycleRecurring) => void
  /** Only the page with the row menu offers it. */
  onDuplicate?: (rt: LifecycleRecurring) => void
  onEditDone: () => void
}) {
  const { t } = useTranslation()
  const refresh = useRefreshAfterLifecycle()
  const [occurrencesOf, setOccurrencesOf] = useState<LifecycleRecurring | null>(null)
  const [recording, setRecording] = useState<{ target: OccurrenceTarget; edit: boolean } | null>(null)
  const [linking, setLinking] = useState<OccurrenceTarget | null>(null)
  const [series, setSeries] = useState<{ rt: LifecycleRecurring; action: SeriesAction } | null>(null)
  const [scope, setScope] = useState<{ rt: LifecycleRecurring; plan: EditPlan } | null>(null)
  const setActive = useMutation({
    mutationFn: ({ rt, active }: { rt: LifecycleRecurring; active: boolean }) =>
      recurringApi.update(rt.id, { is_active: active }),
    onSuccess: (_, { active }) => {
      refresh()
      toast.success(t(`fork.recurringLifecycle.${active ? 'resumed' : 'paused'}`))
    },
    onError: (err) => toast.error(extractApiError(err, t('common.error'))),
  })

  const handle = (rt: LifecycleRecurring, action: RowAction) => {
    // The row shows the series' state (#70): the form edits the stored part, with the series' activity, which
    // it sends back on every save (the part's own could pause the series).
    if (action === 'edit') {
      const stored = schedules.find((other) => other.id === rt.id)
      onEdit(stored ? { ...stored, is_active: rt.is_active } : rt)
    }
    else if (action === 'duplicate') onDuplicate?.(rt)
    else if (action === 'occurrences') setOccurrencesOf(rt)
    else if (action === 'pause' || action === 'resume') setActive.mutate({ rt, active: action === 'resume' })
    else setSeries({ rt, action })
  }

  /** Q16: true when the edit waits for "Apply the change from when?" instead of saving at once. */
  const askScope = (rt: LifecycleRecurring, data: Partial<RecurringTransaction>): boolean => {
    const plan = planEdit(rt, data)
    if (!plan.askScope) return false
    setScope({ rt, plan })
    return true
  }

  const dialogs = (
    <>
      <OccurrencesDialog
        schedule={occurrencesOf}
        parts={schedules}
        canWrite={canWrite}
        onClose={() => setOccurrencesOf(null)}
        onRecord={(target, edit) => setRecording({ target, edit })}
        onLink={setLinking}
      />
      <RecordOccurrenceDialog target={recording?.target ?? null} edit={recording?.edit ?? false} onClose={() => setRecording(null)} />
      <LinkOccurrenceDialog target={linking} onClose={() => setLinking(null)} />
      <SeriesActionDialog
        schedule={series?.rt ?? null}
        action={series?.action ?? null}
        partStarts={series ? seriesParts(series.rt, schedules).map((part) => part.start_date) : undefined}
        onClose={() => setSeries(null)}
      />
      <ChangeFromDialog
        schedule={scope?.rt ?? null}
        plan={scope?.plan ?? null}
        onClose={() => setScope(null)}
        onDone={() => {
          setScope(null)
          onEditDone()
        }}
      />
    </>
  )
  return { handle, askScope, dialogs, busy: setActive.isPending }
}
