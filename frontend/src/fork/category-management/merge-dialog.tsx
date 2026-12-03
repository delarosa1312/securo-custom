import { useMemo, useState } from 'react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'
import { Merge } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { CategorySelect } from '@/components/category-select'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { extractApiError } from '@/lib/api-errors'
import type { Category, CategoryGroup } from '@/types'

import { useMerge, useMergePreview } from './api'
import { MOVE_KEYS } from './types'

const KEY = 'fork.categoryManagement'

/** Fork #122: merge one category into another, showing what moves first. Archives the source unless told otherwise. */
export function MergeCategoryDialog(
  { source, categories, groups, onClose }: {
    source: Category
    categories: Category[]
    groups: CategoryGroup[]
    onClose: () => void
  },
) {
  const { t } = useTranslation()
  const [targetId, setTargetId] = useState('')
  const [archive, setArchive] = useState(true)
  const preview = useMergePreview(source.id, targetId, archive)
  const merge = useMerge()

  const options = useMemo(() => {
    const available = categories.filter((cat) => !cat.is_hidden && cat.id !== source.id)
    const ids = new Set(available.map((cat) => cat.id))
    return {
      categories: available,
      groups: groups
        .filter((group) => !group.is_hidden)
        .map((group) => ({ ...group, categories: (group.categories ?? []).filter((cat) => ids.has(cat.id)) }))
        .filter((group) => group.categories.length > 0),
    }
  }, [categories, groups, source.id])

  const data = preview.data
  const moves = data ? MOVE_KEYS.filter((key) => data.moves[key] > 0) : []
  const blocked = !data || data.blockers.length > 0

  return (
    <Dialog open onOpenChange={(open) => { if (!open && !merge.isPending) onClose() }}>
      <DialogContent className="sm:max-w-md" showCloseButton={!merge.isPending}>
        <DialogHeader>
          <DialogTitle>{t(`${KEY}.mergeTitle`, { name: source.name })}</DialogTitle>
          <DialogDescription>{t(`${KEY}.mergeDescription`)}</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-2">
            <Label>{t(`${KEY}.mergeInto`)}</Label>
            <CategorySelect value={targetId} onChange={setTargetId} categories={options.categories} groups={options.groups} />
          </div>
          {targetId && preview.isError && (
            <p role="alert" className="text-sm text-destructive">{extractApiError(preview.error, t('common.error'))}</p>
          )}
          {data && (
            <div className="space-y-3">
              {moves.length === 0 ? (
                <p className="text-sm text-muted-foreground">{t(`${KEY}.nothingToMove`)}</p>
              ) : (
                <ul className="rounded-lg border border-border divide-y divide-border">
                  {moves.map((key) => (
                    <li key={key} className="flex items-center justify-between px-3 py-2 text-sm">
                      <span className="text-muted-foreground">{t(`${KEY}.moves.${key}`)}</span>
                      <span className="font-medium text-foreground tabular-nums">{data.moves[key]}</span>
                    </li>
                  ))}
                </ul>
              )}
              {data.notes.map((note) => (
                <p key={note} className="text-sm text-muted-foreground">{t(`${KEY}.notes.${note}`, { target: data.target.name })}</p>
              ))}
              {data.blockers.map((text) => (
                <p key={text} role="alert" className="text-sm text-destructive">{text}</p>
              ))}
              <fieldset className="space-y-2">
                <legend className="text-sm font-medium text-foreground">{t(`${KEY}.afterMerge`)}</legend>
                {[true, false].map((value) => (
                  <label key={String(value)} className="flex items-start gap-2 text-sm">
                    <input
                      type="radio"
                      name="merge-archive"
                      className="mt-1"
                      checked={archive === value}
                      onChange={() => setArchive(value)}
                    />
                    <span>
                      <span className="text-foreground">{t(`${KEY}.${value ? 'archive' : 'delete'}`)}</span>
                      <span className="block text-xs text-muted-foreground">{t(`${KEY}.${value ? 'archiveHint' : 'deleteHint'}`)}</span>
                    </span>
                  </label>
                ))}
              </fieldset>
            </div>
          )}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onClose} disabled={merge.isPending}>{t('common.cancel')}</Button>
          <Button
            disabled={blocked || merge.isPending || preview.isFetching}
            variant={archive ? 'default' : 'destructive'}
            onClick={() =>
              merge.mutate(
                { source_id: source.id, target_id: targetId, archive },
                {
                  onSuccess: () => { toast.success(t(`${KEY}.merged`, { name: source.name })); onClose() },
                  onError: (err: unknown) => toast.error(extractApiError(err, t('common.error'))),
                },
              )
            }
          >
            <Merge size={14} className="me-1" />
            {t(archive ? `${KEY}.mergeAndArchive` : `${KEY}.mergeAndDelete`)}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

export function MergeCategoryButton(
  { category, categories, groups }: { category: Category; categories: Category[]; groups: CategoryGroup[] },
) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  return (
    <>
      <button
        className="p-1.5 rounded-md text-muted-foreground hover:text-primary hover:bg-primary/5 transition-colors"
        onClick={() => setOpen(true)}
        title={t(`${KEY}.merge`)}
        aria-label={t(`${KEY}.merge`)}
      >
        <Merge size={13} />
      </button>
      {open && <MergeCategoryDialog source={category} categories={categories} groups={groups} onClose={() => setOpen(false)} />}
    </>
  )
}
