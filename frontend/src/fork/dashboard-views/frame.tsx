// Fork #98: the card the control-center widgets sit in. Upstream's WidgetCard, Empty and Failed are private to
// components/dashboard-widgets.tsx; these match their look so the fork leaves that file untouched.
import type { ReactNode } from 'react'
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { RefreshCw } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Skeleton } from '@/components/ui/skeleton'
import { cn } from '@/lib/utils'
import { AccountScopeEmpty, showsScopeEmpty } from '@/fork/account-scope'
import type { AccountScope } from '@/fork/account-scope'

export function ViewCard({ title, subtitle, action, children, className, testId }: {
  title: string
  subtitle?: ReactNode
  action?: ReactNode
  children: ReactNode
  className?: string
  testId?: string
}) {
  return (
    <section data-testid={testId} className={cn('@container flex h-full flex-col rounded-xl border border-border bg-card shadow-sm', className)}>
      <div className="flex flex-wrap items-start justify-between gap-2 border-b border-border px-4 py-3">
        <div className="min-w-[8rem]">
          <p className="truncate text-sm font-semibold text-foreground">{title}</p>
          {subtitle && <p className="truncate text-xs text-muted-foreground">{subtitle}</p>}
        </div>
        {action && <div className="flex shrink-0 items-center gap-2">{action}</div>}
      </div>
      <div className="flex flex-1 flex-col p-4">{children}</div>
    </section>
  )
}

/** A small pick-one control for a widget's mode (saved with the layout item). */
export function Segmented<T extends string>({ value, options, onChange, label, testId }: {
  value: T
  options: { value: T; label: string }[]
  onChange: (value: T) => void
  label: string
  testId?: string
}) {
  return (
    <div role="group" aria-label={label} data-testid={testId} className="flex rounded-md border border-border p-0.5 text-xs">
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={value === o.value}
          onClick={() => onChange(o.value)}
          className={cn('rounded px-2 py-0.5', value === o.value ? 'bg-muted font-medium text-foreground' : 'text-muted-foreground')}
        >
          {o.label}
        </button>
      ))}
    </div>
  )
}

export function SeeAll({ to, label }: { to: string; label: string }) {
  return (
    <Link to={to} className="shrink-0 text-xs font-medium text-primary hover:underline">
      {label} <span aria-hidden="true" className="rtl-mirror">&rarr;</span>
    </Link>
  )
}

export function LoadFailed({ onRetry }: { onRetry: () => void }) {
  const { t } = useTranslation()
  return (
    <div className="flex flex-1 flex-col items-center justify-center gap-2 py-6 text-center">
      <p className="text-sm text-muted-foreground">{t('widgets.loadFailed')}</p>
      <Button variant="outline" size="sm" onClick={onRetry}>
        <RefreshCw size={14} className="me-1" />
        {t('common.retry')}
      </Button>
    </div>
  )
}

/** The body every view shares: nothing selected, loading, failed, or the content. */
export function ViewBody<T>({ scope, query, height = 'h-32', children }: {
  scope: AccountScope
  query: ReturnType<typeof useQuery<T>>
  height?: string
  children: (data: T) => ReactNode
}) {
  if (scope.isNone) {
    // The box that offers accounts back only when someone chose none; an empty Collection is just empty (#96).
    return showsScopeEmpty(scope) ? <AccountScopeEmpty scope={scope} /> : <NoAccounts />
  }
  if (query.isError) return <LoadFailed onRetry={() => void query.refetch()} />
  if (!query.data) return <Skeleton className={cn('w-full', height)} />
  return <>{children(query.data)}</>
}

function NoAccounts() {
  const { t } = useTranslation()
  return <p className="flex flex-1 items-center justify-center py-6 text-center text-sm text-muted-foreground">{t('fork.dashboardViews.noAccounts')}</p>
}
