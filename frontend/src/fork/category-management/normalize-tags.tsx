import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'
import { Tags } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { extractApiError } from '@/lib/api-errors'

import { useTagMigration, useTagMigrationPreview } from './api'

const KEY = 'fork.categoryManagement.tags'

/** Fork #122: tags imported as a notes line become native hashtags. Nothing is written until Apply. */
export function NormalizeTagsDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  const { t } = useTranslation()
  const preview = useTagMigrationPreview(open)
  const migrate = useTagMigration()
  const data = preview.data
  const ids = data?.items.map((item) => item.id) ?? []

  return (
    <Dialog open={open} onOpenChange={(next) => { if (!migrate.isPending) onOpenChange(next) }}>
      <DialogContent className="sm:max-w-lg" showCloseButton={!migrate.isPending}>
        <DialogHeader>
          <DialogTitle>{t(`${KEY}.title`)}</DialogTitle>
          <DialogDescription>{t(`${KEY}.description`)}</DialogDescription>
        </DialogHeader>
        {preview.isError && <p role="alert" className="text-sm text-destructive">{extractApiError(preview.error, t('common.error'))}</p>}
        {data && (
          data.items.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              {t(`${KEY}.nothing`, { done: data.already_done })}
            </p>
          ) : (
            <div className="space-y-3">
              <p className="text-sm text-foreground">
                {t(`${KEY}.summary`, { count: data.to_change, tags: data.new_tags.join(' ') })}
              </p>
              <ul className="max-h-64 overflow-y-auto rounded-lg border border-border divide-y divide-border">
                {data.items.map((item) => (
                  <li key={item.id} className="px-3 py-2 text-sm">
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate text-foreground">{item.description}</span>
                      <span className="shrink-0 text-xs text-muted-foreground tabular-nums">{item.date}</span>
                    </div>
                    <div className="text-xs text-muted-foreground">{t(`${KEY}.adds`, { tags: item.add.join(' ') })}</div>
                  </li>
                ))}
              </ul>
              {data.truncated && <p className="text-xs text-muted-foreground">{t(`${KEY}.truncated`, { shown: data.items.length })}</p>}
              <p className="text-xs text-muted-foreground">{t(`${KEY}.keeps`)}</p>
            </div>
          )
        )}
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={migrate.isPending}>{t('common.close')}</Button>
          {data && data.items.length > 0 && (
            <Button
              disabled={migrate.isPending}
              onClick={() =>
                migrate.mutate(ids, {
                  onSuccess: (done) => { toast.success(t(`${KEY}.done`, { count: done.changed })) },
                  onError: (err: unknown) => toast.error(extractApiError(err, t('common.error'))),
                })
              }
            >
              {t(`${KEY}.apply`, { count: data.items.length })}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function NormalizeTagsButton() {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button variant="outline" size="sm" className="gap-1.5 h-8" onClick={() => setOpen(true)} title={t(`${KEY}.title`)}>
        <Tags size={13} /> <span className="hidden sm:inline">{t(`${KEY}.open`)}</span>
      </Button>
      <NormalizeTagsDialog open={open} onOpenChange={setOpen} />
    </>
  )
}
