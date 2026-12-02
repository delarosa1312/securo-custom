import { useTranslation } from 'react-i18next'

import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCurrency } from '@/lib/format'
import type { ProposalData } from '@/lib/agent-proposals'
import { showDate } from '@/fork/recurring-lifecycle/format'

import type { TransactionDeleteKind } from './kinds'
import type { DeletionRow, DeletionPreview } from './types'

const KEY = 'fork.transactionDelete.proposal'

/** Fork #33: the rows a delete or cancellation removes and, for a cancellation, the parcels that stay and why. */
export function TransactionDeleteList({ kind, data }: { kind: TransactionDeleteKind; data: ProposalData }) {
  const { t } = useTranslation()
  const d = data as unknown as DeletionPreview
  const kept = d.kept ?? []
  if (!d.deleted?.length) return null
  return (
    <div className="mt-1.5 text-[12px] border rounded px-2 py-1.5 bg-background/40 space-y-1.5">
      <DeletionSection
        title={t(kind === 'cancel_installments' ? `${KEY}.cancelled` : `${KEY}.deleted`)}
        rows={d.deleted}
        withAccount={kind === 'delete_transaction'}
      />
      {kept.length > 0 && <DeletionSection title={t(`${KEY}.stays`)} rows={kept} muted />}
    </div>
  )
}

// The backend's English text stands in for a code this version does not know.
function warningTexts(row: DeletionRow, { t, i18n }: ReturnType<typeof useTranslation>): string[] {
  const codes = row.warning_codes ?? []
  return (row.warnings ?? []).map((text, i) => {
    const key = `${KEY}.warning.${codes[i]}`
    return codes[i] && i18n.exists(key) ? t(key) : text
  })
}

export function DeletionSection({ title, rows, muted, withAccount, heldKey = `${KEY}.held` }: {
  title: string
  rows: DeletionRow[]
  muted?: boolean
  withAccount?: boolean
  /** Where the reasons a row stays are worded (#27 words them for a payoff). */
  heldKey?: string
}) {
  const translation = useTranslation()
  const { t } = translation
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  return (
    <div>
      <div className="text-muted-foreground mb-0.5">{title}</div>
      <ul className="space-y-0.5">
        {rows.map((row) => {
          const parts = [
            row.parcel ?? row.description,
            showDate(row.date, dateLocale, true),
            ...(withAccount && row.account ? [row.account] : []),
            t(row.status === 'posted' ? 'transactions.statusPosted' : 'transactions.statusPending'),
          ]
          return (
            <li key={row.id} className={muted ? 'text-muted-foreground' : undefined}>
              <div className="flex justify-between gap-3">
                <span>{parts.join(' · ')}</span>
                <span className="tabular-nums">{mask(formatCurrency(Number(row.amount), row.currency, locale))}</span>
              </div>
              {row.note && (
                <div className="text-[11px]">
                  {row.note_code
                    ? t(`${heldKey}.${row.note_code}`, { date: showDate(row.date, dateLocale, true) })
                    : row.note}
                </div>
              )}
              {warningTexts(row, translation).map((warning) => (
                <div key={warning} className="text-[11px] text-amber-700 dark:text-amber-300">{warning}</div>
              ))}
            </li>
          )
        })}
      </ul>
    </div>
  )
}
