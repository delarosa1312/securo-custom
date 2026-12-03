// Fork #98: each account's confirmed and projected balance, and the totals the dashboard card shows.
import { Link } from 'react-router-dom'
import { useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { AlertCircle } from 'lucide-react'

import { accounts as accountsApi } from '@/lib/api'
import { AccountIcon } from '@/components/account-icon'
import { cn } from '@/lib/utils'
import { AccountScopeSelector } from '@/fork/account-scope'
import { dashboardViews, type AccountBalances } from './api'
import { ViewBody, ViewCard } from './frame'
import { signedClass, useFormat, useViewSelection } from './hooks'
import { DASHBOARD_VIEW_IDS } from './view-ids'

export function AccountBalancesWidget({ month, currency }: { month: string; currency: string }) {
  const { t } = useTranslation()
  const { scope, selection, key, enabled } = useViewSelection(DASHBOARD_VIEW_IDS.accountBalances, month, 'all')
  const query = useQuery<AccountBalances>({
    queryKey: ['dashboard', 'fork-account-balances', ...key],
    queryFn: () => dashboardViews.accountBalances(selection),
    enabled,
  })
  // The accounts' own look (logo, icon, colour) for the avatars; the list is cached by the selector too.
  const { data: accountList } = useQuery({ queryKey: ['accounts'], queryFn: () => accountsApi.list() })
  const look = new Map((accountList ?? []).map((a) => [a.id, a]))
  const f = useFormat(query.data?.currency ?? currency)
  const data = query.data
  const subtitle = data && t('fork.dashboardViews.datesLine', {
    confirmed: f.day(data.confirmed_on),
    projected: f.day(data.projected_on),
  })

  return (
    <ViewCard
      testId="fork-account-balances"
      title={t('fork.dashboardViews.accountBalances.title')}
      subtitle={subtitle}
      action={<AccountScopeSelector scope={scope} />}
    >
      <ViewBody scope={scope} query={query}>
        {(d) => d.accounts.length === 0 ? (
          <p className="py-6 text-center text-sm text-muted-foreground">{t('fork.dashboardViews.accountBalances.none')}</p>
        ) : (
          <div className="flex flex-1 flex-col gap-3 text-xs">
            <table className="w-full tabular-nums">
              <thead>
                <tr className="text-xs text-muted-foreground">
                  <th className="pb-1 text-start font-medium">{t('fork.dashboardViews.account')}</th>
                  <th className="pb-1 text-end font-medium">{t(`fork.dashboardViews.confirmed.${d.confirmed_kind}`)}</th>
                  {d.has_projection && <th className="pb-1 text-end font-medium">{t('fork.dashboardViews.projected')}</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-border">
                {d.accounts.map((row) => (
                  <tr key={row.id}>
                    <td className="w-full max-w-0 py-1.5 pe-2">
                      <Link to={`/accounts/${row.id}`} className="flex min-w-0 items-center gap-1.5 hover:underline">
                        <AccountIcon account={look.get(row.id) ?? { type: row.type }} size="xs" />
                        <span className="truncate">{row.display_name || row.name}</span>
                        {row.group === 'reserved' && (
                          <span className="shrink-0 rounded bg-muted px-1 text-[10px] text-muted-foreground">
                            {t('fork.dashboardViews.accountBalances.reserved')}
                          </span>
                        )}
                      </Link>
                    </td>
                    <td className={cn('whitespace-nowrap py-1.5 ps-3 text-end', signedClass(row.confirmed))}>{f.money(row.confirmed, row.currency)}</td>
                    {d.has_projection && (
                      <td className={cn('whitespace-nowrap py-1.5 ps-3 text-end font-medium', signedClass(row.projected))}>{f.money(row.projected, row.currency)}</td>
                    )}
                  </tr>
                ))}
              </tbody>
            </table>
            <table className="mt-auto w-full border-t border-border tabular-nums" data-testid="fork-account-balances-totals">
              <tbody>
                {(['available', 'reserved', 'other'] as const)
                  .filter((group) => group !== 'other' || d.totals.other.confirmed !== 0 || d.totals.other.projected !== 0)
                  .map((group) => (
                    <tr key={group} className="text-muted-foreground">
                      <td className="pt-1.5">{t(`fork.dashboardViews.accountBalances.${group}Total`)}</td>
                      <td className="pt-1.5 text-end">{f.money(d.totals[group].confirmed)}</td>
                      {d.has_projection && <td className="pt-1.5 text-end">{f.money(d.totals[group].projected)}</td>}
                    </tr>
                  ))}
                {d.totals.assets !== 0 && (
                  <tr className="text-muted-foreground">
                    <td className="pt-1.5">{t('fork.dashboardViews.accountBalances.assetsTotal')}</td>
                    <td className="pt-1.5 text-end">{f.money(d.totals.assets)}</td>
                    {d.has_projection && <td className="pt-1.5 text-end">{f.money(d.totals.assets)}</td>}
                  </tr>
                )}
                {d.has_projection && (['open_invoices', 'unassigned'] as const).filter((k) => d.totals[k] !== 0).map((k) => (
                  <tr key={k} className="text-muted-foreground">
                    <td className="pt-1.5">{t(`fork.dashboardViews.accountBalances.${k}`)}</td>
                    <td className="pt-1.5 text-end">{f.money(0)}</td>
                    <td className="pt-1.5 text-end">{f.money(d.totals[k])}</td>
                  </tr>
                ))}
                <tr className="font-semibold">
                  <td className="pt-1.5">{t('fork.dashboardViews.accountBalances.total')}</td>
                  <td className={cn('pt-1.5 text-end', signedClass(d.totals.confirmed))}>{f.money(d.totals.confirmed)}</td>
                  {d.has_projection && <td className={cn('pt-1.5 text-end', signedClass(d.totals.projected))}>{f.money(d.totals.projected)}</td>}
                </tr>
              </tbody>
            </table>
            {d.totals.fx_fallback && (
              <p className="flex items-start gap-1 text-xs text-amber-700 dark:text-amber-400">
                <AlertCircle size={12} className="mt-0.5 shrink-0" />
                <span>{t('transactions.fxFallbackBanner')}</span>
              </p>
            )}
          </div>
        )}
      </ViewBody>
    </ViewCard>
  )
}
