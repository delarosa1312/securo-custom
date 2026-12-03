import { ChevronDown } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { cn } from '@/lib/utils'

/**
 * The "More" disclosure of the transaction dialog. The children stay mounted while collapsed (hidden with the
 * `hidden` attribute), so the sections that own state (splits, groups) keep it and what they hold is still saved.
 */
export function MoreSection({
  open,
  onToggle,
  children,
  summary,
  id,
}: {
  open: boolean
  onToggle: () => void
  children: React.ReactNode
  /** What is set inside, shown while collapsed, so nothing is hidden silently. */
  summary?: string
  id: string
}) {
  const { t } = useTranslation()
  return (
    <div className="rounded-md border border-border" data-testid="transaction-more">
      <button
        type="button"
        onClick={onToggle}
        aria-expanded={open}
        aria-controls={`${id}-more`}
        className="flex w-full items-center justify-between gap-2 rounded-md px-3 py-2 text-sm font-medium outline-none hover:bg-muted/50 focus-visible:ring-2 focus-visible:ring-ring"
      >
        <span>{t('fork.transactionEntry.more')}</span>
        <span className="flex min-w-0 items-center gap-2 text-xs font-normal text-muted-foreground">
          {!open && summary && <span className="truncate">{summary}</span>}
          <ChevronDown size={16} className={cn('shrink-0 transition-transform', open && 'rotate-180')} />
        </span>
      </button>
      <div id={`${id}-more`} hidden={!open} className="space-y-4 border-t border-border p-3">
        {children}
      </div>
    </div>
  )
}
