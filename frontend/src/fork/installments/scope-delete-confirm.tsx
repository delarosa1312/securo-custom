// Fork #44 (D-020, Q-#44 "Second dialog"): asked only when a parcel of the chosen range stays.
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { DeletionSection } from '@/fork/transaction-delete/preview-list'
import { useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCurrency } from '@/lib/format'

import { deletedParcels, type ScopeDeleteConfirmProps } from './use-scope-delete-confirm'

const KEY = 'fork.scopeDelete'
const LISTS = 'fork.transactionDelete.proposal'

export function ScopeDeleteConfirmDialog({ preview, busy, onConfirm, onClose }: ScopeDeleteConfirmProps) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const { mask } = usePrivacyMode()
  const first = preview?.deleted[0]
  if (!preview || !first) return null
  const count = deletedParcels(preview)
  const after = preview.series_after?.[0]
  const left = after?.numbers?.length
    ? t(`${KEY}.left`, {
        parcels: new Intl.ListFormat(locale, { type: 'conjunction' }).format(
          after.numbers.map((number) => `${number}/${after.parcels}`),
        ),
        total: mask(formatCurrency(Number(after.total), first.currency, locale)),
      })
    : ''
  return (
    <Dialog open onOpenChange={(next) => !next && onClose()}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>{t(`${KEY}.title`, { count })}</DialogTitle>
          <DialogDescription>
            {t(`${KEY}.description`, { description: first.description, account: first.account ?? '' })}
            {left}
          </DialogDescription>
        </DialogHeader>
        <div className="text-[0.8125rem] border rounded px-3 py-2 space-y-2">
          <DeletionSection title={t(`${LISTS}.deleted`)} rows={preview.deleted} />
          <DeletionSection title={t(`${LISTS}.stays`)} rows={preview.kept ?? []} muted />
        </div>
        <DialogFooter className="gap-2">
          <Button variant="outline" onClick={onClose} disabled={busy}>
            {t('common.cancel')}
          </Button>
          <Button variant="destructive" autoFocus onClick={onConfirm} disabled={busy}>
            {busy ? t('common.loading') : t(`${KEY}.confirm`, { count })}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
