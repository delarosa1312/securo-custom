import { useTranslation } from 'react-i18next'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'

/** Asked when the transaction dialog is closed with changes that were not saved. */
export function DiscardChangesDialog({
  open,
  onKeep,
  onDiscard,
}: {
  open: boolean
  onKeep: () => void
  onDiscard: () => void
}) {
  const { t } = useTranslation()
  return (
    <Dialog open={open} onOpenChange={(next) => !next && onKeep()}>
      <DialogContent className="sm:max-w-sm" data-testid="discard-dialog">
        <DialogHeader>
          <DialogTitle>{t('fork.transactionEntry.discardTitle')}</DialogTitle>
          <DialogDescription>{t('fork.transactionEntry.discardBody')}</DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button type="button" variant="outline" onClick={onDiscard}>
            {t('fork.transactionEntry.discard')}
          </Button>
          <Button type="button" onClick={onKeep} autoFocus>
            {t('fork.transactionEntry.keepEditing')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
