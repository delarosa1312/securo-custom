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
      <div className="flex items-start justify-between gap-2 border-b border-border px-5 py-4">
        <div className="min-w-0">
          <p className="truncate text-sm font-semibold text-foreground">{title}</p>
          {subtitle && <p className="truncate text-[11px] text-muted-foreground">{subtitle}</p>}
        </div>
        {action && <div className="flex shrink-0 items-center gap-2">{action}</div>}
      </div>
      <div className="flex flex-1 flex-col p-5">{children}</div>
    </section>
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
