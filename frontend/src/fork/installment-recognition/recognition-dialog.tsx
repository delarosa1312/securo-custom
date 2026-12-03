import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'

import { Dialog, DialogContent, DialogDescription, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { useWorkspace } from '@/contexts/workspace-context'

import '@/fork/i18n'

import {
  applyRecognition, cancelStale, settleSeries, undoRecognition, unsettleSeries, useRecognition, useRecognitionWrite, useSettlement,
} from './api'
import { CandidateCard } from './candidate-card'
import { refusalCode } from './format'
import { RecognizedList } from './recognized-list'

const KEY = 'fork.installmentRecognition'

/** #28: candidate installment purchases among imported rows. Nothing is written until one is applied, on its own. */
export function RecognitionDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const { t } = useTranslation()
  const { canWrite } = useWorkspace()
  const preview = useRecognition(open)
  const settlement = useSettlement(open)
  const settle = useRecognitionWrite(settleSeries)
  const unsettle = useRecognitionWrite(unsettleSeries)
  const cancel = useRecognitionWrite(cancelStale)
  const apply = useRecognitionWrite(applyRecognition)
  const undo = useRecognitionWrite(undoRecognition)
  const busy = apply.isPending || undo.isPending || settle.isPending || unsettle.isPending || cancel.isPending
  const data = preview.data

  const refused = (error: unknown) => {
    const code = refusalCode(error)
    toast.error(t(
      code === 'duplicate' ? `${KEY}.duplicateRefused`
        : code === 'not_combinable' ? `${KEY}.notCombinable`
          : code === 'not_undoable' ? `${KEY}.notUndoable`
          : code === 'changed' || code === 'not_recognized' ? `${KEY}.changed` : `${KEY}.failed`,
    ))
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-2xl max-h-[85vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>{t(`${KEY}.title`)}</DialogTitle>
          <DialogDescription>{t(`${KEY}.description`)}</DialogDescription>
        </DialogHeader>
        {preview.isLoading && <p className="text-sm text-muted-foreground">{t(`${KEY}.loading`)}</p>}
        {preview.isError && <p role="alert" className="text-sm text-destructive">{t(`${KEY}.failed`)}</p>}
        {data && (
          <div className="space-y-4">
            {data.candidates.length === 0 ? (
              <p className="text-sm text-muted-foreground" data-testid="recognition-empty">{t(`${KEY}.empty`)}</p>
            ) : (
              <ul className="space-y-3" aria-label={t(`${KEY}.candidatesLabel`)}>
                {data.candidates.map((c) => (
                  <CandidateCard
                    key={c.parcels[0].id}
                    candidate={c}
                    asOf={data.as_of}
                    canWrite={canWrite}
                    busy={busy}
                    onApply={(options) => apply.mutate(options, {
                      onSuccess: () => toast.success(t(options.combine ? `${KEY}.combined` : `${KEY}.applied`)),
                      onError: refused,
                    })}
                  />
                ))}
              </ul>
            )}
            <RecognizedList
              series={data.recognized}
              canWrite={canWrite}
              busy={busy}
              settlement={settlement.data ?? []}
              onUndo={(id) => undo.mutate(id, {
                onSuccess: () => toast.success(t(`${KEY}.undone`)),
                onError: refused,
              })}
              onSettle={(seriesId, purchaseTotal) => settle.mutate({ seriesId, purchaseTotal }, {
                onSuccess: () => toast.success(t(`${KEY}.settled`)),
                onError: refused,
              })}
              onUnsettle={(seriesId) => unsettle.mutate(seriesId, {
                onSuccess: () => toast.success(t(`${KEY}.unsettled`)),
                onError: refused,
              })}
              onCancelStale={(seriesId, ids) => cancel.mutate({ seriesId, ids }, {
                onSuccess: () => toast.success(t(`${KEY}.staleCancelled`)),
                onError: refused,
              })}
            />
          </div>
        )}
      </DialogContent>
    </Dialog>
  )
}
