import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ChevronDown, ChevronUp } from 'lucide-react'

import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCurrency, ltrAmount } from '@/lib/format'
import { cn } from '@/lib/utils'
import { showDate } from '@/fork/recurring-lifecycle/format'

import { AccountMark } from '@/fork/account-appearance/account-mark' // fork #119

import type { LedgerFigures, LedgerResponse } from './types'

type FigureKey = keyof LedgerFigures

/** Balances and moves that can go either way read with their sign; income, expenses and transfers as amounts. */
const SIGNED: ReadonlySet<FigureKey> = new Set(['opening', 'closing', 'net', 'transfers_internal', 'other', 'adjustment'])

/** Lines of the summary; the optional ones only show when not zero in either column. */
const LINES: { key: FigureKey; optional?: boolean; strong?: boolean }[] = [
  { key: 'opening', strong: true },
  { key: 'income' },
  { key: 'expense' },
  { key: 'transfers_in' },
  { key: 'transfers_out' },
  { key: 'transfers_internal', optional: true },
  { key: 'other', optional: true },
  { key: 'adjustment', optional: true },
  { key: 'net' },
  { key: 'closing', strong: true },
]

/**
 * Fork #97 (L2): the selection's figures beside the ledger, confirmed and projected, every number from the
 * server. On a phone it starts folded to the two closing balances.
 */
export function LedgerSummary({ data }: { data: LedgerResponse }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const [open, setOpen] = useState(false)
  const money = (value: string, signed = false) => {
    const n = Number(value)
    const text = formatCurrency(signed ? n : Math.abs(n), data.currency, locale)
    return mask(ltrAmount(signed && n > 0 ? `+${text}` : text))
  }
  const lines = LINES.filter(
    (line) => !line.optional || Number(data.confirmed[line.key]) !== 0 || Number(data.projected[line.key]) !== 0,
  )
  const closingDay = showDate(data.to_date, dateLocale, true)
  const confirmedDay = showDate(data.to_date < data.today ? data.to_date : data.today, dateLocale, true)

  return (
    <section className="rounded-xl border bg-card text-card-foreground" data-testid="ledger-summary" aria-label={t('fork.ledger.summary.title')}>
      <button
        type="button"
        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left md:cursor-default"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
      >
        <span className="text-sm font-semibold">{t('fork.ledger.summary.title')}</span>
        <span className="flex items-center gap-4 text-sm tabular-nums md:hidden">
          <span>
            <span className="block text-[11px] text-muted-foreground">{t('fork.ledger.summary.confirmed')}</span>
            {money(data.confirmed.closing, true)}
          </span>
          <span>
            <span className="block text-[11px] text-muted-foreground">{t('fork.ledger.summary.projected')}</span>
            <span className="font-semibold">{money(data.projected.closing, true)}</span>
          </span>
          {open ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
        </span>
      </button>
      <div className={cn('grid gap-4 border-t px-4 py-3 md:grid md:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]', !open && 'hidden md:grid')}>
        <table className="w-full text-sm" data-testid="ledger-figures">
          <thead>
            <tr className="text-xs text-muted-foreground">
              <th className="py-1 text-left font-normal"><span className="sr-only">{t('fork.ledger.summary.figure')}</span></th>
              <th className="py-1 text-right font-normal">
                {t('fork.ledger.summary.confirmed')}
                <span className="block text-[11px]">{confirmedDay}</span>
              </th>
              <th className="py-1 text-right font-normal">
                {t('fork.ledger.summary.projected')}
                <span className="block text-[11px]">{closingDay}</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {lines.map((line) => (
              <tr key={line.key} className={cn(line.strong && 'font-semibold', line.key === 'closing' && 'border-t')} data-testid={`ledger-figure-${line.key}`}>
                <td className="py-1 pr-2">{t(`fork.ledger.figures.${line.key}`)}</td>
                <td className="py-1 text-right tabular-nums">{money(data.confirmed[line.key], SIGNED.has(line.key))}</td>
                <td className="py-1 text-right tabular-nums">{money(data.projected[line.key], SIGNED.has(line.key))}</td>
              </tr>
            ))}
          </tbody>
        </table>
        <table className="w-full text-sm" data-testid="ledger-accounts">
          <thead>
            <tr className="text-xs text-muted-foreground">
              <th className="py-1 text-left font-normal">{t('fork.ledger.summary.account')}</th>
              <th className="py-1 text-right font-normal">{t('fork.ledger.summary.confirmed')}</th>
              <th className="py-1 text-right font-normal">{t('fork.ledger.summary.projected')}</th>
            </tr>
          </thead>
          <tbody>
            {data.accounts.map((account) => (
              <tr key={account.account_id} data-testid="ledger-account-row">
                <td className="max-w-0 py-1 pr-2"><span className="flex items-center gap-1.5"><AccountMark accountId={account.account_id} /><span className="truncate">{account.name}</span></span></td>
                <td className="py-1 text-right tabular-nums">{money(account.confirmed, true)}</td>
                <td className="py-1 text-right tabular-nums">{money(account.closing_projected, true)}</td>
              </tr>
            ))}
            {Number(data.unassigned_projected) !== 0 && (
              <tr className="text-muted-foreground">
                <td className="py-1 pr-2">{t('fork.ledger.summary.invoices')}</td>
                <td className="py-1 text-right" aria-label={t('fork.ledger.summary.none')} />
                <td className="py-1 text-right tabular-nums">{money(data.unassigned_projected, true)}</td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </section>
  )
}
