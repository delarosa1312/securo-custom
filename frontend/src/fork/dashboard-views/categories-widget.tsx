// Fork #98: income or expenses by category for the month, a refund netted in its own category.
import { useState } from 'react'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'

import { CategoryIcon } from '@/components/category-icon'
import { cn } from '@/lib/utils'
import { AccountScopeSelector } from '@/fork/account-scope'
import { dashboardViews, type CategoryBreakdown } from './api'
import { ViewBody, ViewCard } from './frame'
import { useFormat, useViewSelection } from './hooks'
import { DASHBOARD_VIEW_IDS } from './view-ids'

type Side = 'income' | 'expenses'

export function CategoriesWidget({ month, currency }: { month: string; currency: string }) {
  const { t } = useTranslation()
  const [side, setSide] = useState<Side>('income')
  const { scope, selection, key, enabled } = useViewSelection(DASHBOARD_VIEW_IDS.categories, month, 'all')
  const query = useQuery<CategoryBreakdown>({
    queryKey: ['dashboard', 'fork-categories', ...key],
    queryFn: () => dashboardViews.categories(selection),
    enabled,
  })
  const f = useFormat(query.data?.currency ?? currency)
  const toggle = (
    <div role="group" aria-label={t('fork.dashboardViews.categories.title')} className="flex rounded-md border border-border p-0.5 text-[11px]">
      {(['income', 'expenses'] as const).map((s) => (
        <button
          key={s}
          type="button"
          aria-pressed={side === s}
          onClick={() => setSide(s)}
          className={cn('rounded px-2 py-0.5', side === s ? 'bg-muted font-medium text-foreground' : 'text-muted-foreground')}
        >
          {t(`fork.dashboardViews.categories.${s}`)}
        </button>
      ))}
    </div>
  )

  return (
    <ViewCard testId="fork-categories" title={t('fork.dashboardViews.categories.title')} action={<>{toggle}<AccountScopeSelector scope={scope} /></>}>
      <ViewBody scope={scope} query={query}>
        {(d) => {
          const lines = d[side]
          const total = side === 'income' ? d.income_total : d.expenses_total
          const top = Math.max(...lines.map((l) => l.projected), 1)
          return lines.length === 0 ? (
            <p className="py-6 text-center text-sm text-muted-foreground">{t(`fork.dashboardViews.categories.none.${side}`)}</p>
          ) : (
            <div className="flex flex-1 flex-col gap-2">
              <p className="text-xs text-muted-foreground">
                {t('fork.dashboardViews.categories.total', { confirmed: f.money(total.confirmed), projected: f.money(total.projected) })}
              </p>
              <ul className="space-y-2">
                {lines.map((line) => (
                  <li key={line.category_id ?? 'none'} className="text-xs">
                    <div className="flex items-center gap-2">
                      <CategoryIcon icon={line.icon} color={line.color} size="sm" />
                      <span className="min-w-0 flex-1 truncate">{line.name ?? t('fork.dashboardViews.categories.uncategorized')}</span>
                      <span className="tabular-nums text-muted-foreground">{f.money(line.confirmed)}</span>
                      <span className="w-24 text-end font-semibold tabular-nums">{f.money(line.projected)}</span>
                    </div>
                    <div className="ms-7 mt-1 h-1 rounded bg-muted">
                      <div className="h-1 rounded" style={{ width: `${(line.projected / top) * 100}%`, background: line.color ?? 'var(--color-primary)' }} />
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )
        }}
      </ViewBody>
    </ViewCard>
  )
}
