// Fork F-007 (issue #10, Q25): the account page and the dashboard ask which installments to delete, as the
// Transactions page does, with upstream's own dialog wording (useInstallmentDelete opens it).
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'

import { ScopeDeleteConfirmDialog } from './scope-delete-confirm'
import type { DeleteScopeDialogProps } from './use-installment-delete'

export function InstallmentDeleteScopeDialog({ open, busy, onChoose, onClose, confirm }: DeleteScopeDialogProps) {
  const { t } = useTranslation()
  return (
    <>
    <Dialog open={open} onOpenChange={(next) => !next && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t('transactions.installmentScopeTitle')}</DialogTitle>
        </DialogHeader>
        <p className="text-sm text-muted-foreground">{t('transactions.installmentScopeDeleteDesc')}</p>
        <DialogFooter className="flex-col sm:flex-row sm:justify-end gap-2">
          <Button autoFocus onClick={() => onChoose('this')} disabled={busy} className="justify-center">
            {busy ? t('common.loading') : t('transactions.installmentScopeThis')}
          </Button>
          <Button variant="outline" onClick={() => onChoose('future')} disabled={busy} className="justify-center">
            {t('transactions.installmentScopeFuture')}
          </Button>
          <Button variant="outline" onClick={() => onChoose('all')} disabled={busy} className="justify-center">
            {t('transactions.installmentScopeAll')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
    <ScopeDeleteConfirmDialog {...confirm} />
    </>
  )
}
