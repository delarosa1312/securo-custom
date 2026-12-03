import { Clock, CircleCheck, Paperclip } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { cn } from '@/lib/utils'

const base =
  'inline-flex h-9 items-center gap-1.5 rounded-md px-2 text-xs font-medium text-muted-foreground outline-none transition-colors hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50'

/** The posted/pending choice as a compact switch in the footer: icon and a short word, never colour alone. */
export function StatusToggle({
  pending,
  onToggle,
  disabled,
}: {
  pending: boolean
  onToggle: () => void
  disabled?: boolean
}) {
  const { t } = useTranslation()
  return (
    <button
      type="button"
      role="switch"
      aria-checked={pending}
      aria-label={t('transactions.colStatus')}
      title={t('fork.transactionEntry.statusHint')}
      disabled={disabled}
      onClick={onToggle}
      data-testid="status-toggle"
      className={cn(base, pending && 'bg-amber-500/15 text-amber-700 dark:text-amber-400')}
    >
      {pending ? <Clock size={16} /> : <CircleCheck size={16} />}
      <span>{pending ? t('transactions.statusPending') : t('transactions.statusPosted')}</span>
    </button>
  )
}

/** The attachment area stays folded until asked for; the count says what is already attached. */
export function AttachmentsToggle({
  open,
  count,
  onToggle,
}: {
  open: boolean
  count: number
  onToggle: () => void
}) {
  const { t } = useTranslation()
  return (
    <button
      type="button"
      aria-expanded={open}
      aria-label={t('fork.transactionEntry.attachments')}
      title={t('fork.transactionEntry.attachments')}
      onClick={onToggle}
      data-testid="attachments-toggle"
      className={cn(base, open && 'bg-muted text-foreground')}
    >
      <Paperclip size={16} />
      {count > 0 && <span>{count}</span>}
    </button>
  )
}
