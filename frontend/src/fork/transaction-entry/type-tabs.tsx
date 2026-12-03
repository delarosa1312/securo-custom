import { KIND_TEXT_CLASS } from '@/fork/readability/kind-style' // fork #146
import { useTranslation } from 'react-i18next'
import { cn } from '@/lib/utils'
import type { CreateKind } from './create-events'

/** Expense, Income and Transfer as tabs at the top of the one dialog; the amount and description carry across. */
export function TypeTabs({
  value,
  onChange,
  disabled = false,
  withTransfer = true,
}: {
  value: CreateKind
  onChange: (kind: CreateKind) => void
  disabled?: boolean
  withTransfer?: boolean
}) {
  const { t } = useTranslation()
  const kinds: CreateKind[] = withTransfer ? ['expense', 'income', 'transfer'] : ['expense', 'income']
  return (
    <div role="tablist" aria-label={t('transactions.type')} className="inline-flex w-full rounded-lg bg-muted p-1" data-testid="type-tabs">
      {kinds.map((kind) => (
        <button
          key={kind}
          type="button"
          role="tab"
          aria-selected={value === kind}
          disabled={disabled}
          data-testid={`type-tab-${kind}`}
          onClick={() => onChange(kind)}
          onKeyDown={(e) => {
            const i = kinds.indexOf(kind)
            const next = e.key === 'ArrowRight' ? kinds[i + 1] : e.key === 'ArrowLeft' ? kinds[i - 1] : undefined
            if (!next) return
            e.preventDefault()
            onChange(next)
            ;(e.currentTarget.parentElement?.querySelector(`[data-testid="type-tab-${next}"]`) as HTMLElement | null)?.focus()
          }}
          className={cn(
            'flex-1 rounded-md px-3 py-1.5 text-sm font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50',
            value === kind ? `bg-background shadow-sm ${KIND_TEXT_CLASS[kind]}` : 'text-muted-foreground hover:text-foreground',
          )}
        >
          {t(`fork.transactionEntry.kind.${kind}`)}
        </button>
      ))}
    </div>
  )
}
