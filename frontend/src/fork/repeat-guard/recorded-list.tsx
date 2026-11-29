import { useTranslation } from 'react-i18next'

import { showDate } from '@/fork/recurring-lifecycle/format'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { formatCurrency } from '@/lib/format'

import type { RecordedRow, RepeatFields } from './types'

const KEY = 'fork.repeatGuard'

/** Fork #53: on the new-transaction card, the same row already recorded and rows alike within three days. */
export function RecordedList({ fields, flagged }: { fields: RepeatFields; flagged: boolean }) {
  const { t } = useTranslation()
  const exact = fields.already_recorded ?? []
  const similar = fields.similar_recorded ?? []
  if (!exact.length && !similar.length && !flagged) return null
  return (
    <div className="mt-1.5 space-y-1.5 text-[12px]">
      {exact.length > 0 && (
        <div className="border border-amber-300 rounded px-2 py-1.5 bg-amber-100/60 dark:bg-amber-900/25 text-amber-900 dark:text-amber-200">
          <div className="font-semibold mb-0.5">{t(`${KEY}.alreadyRecorded`)}</div>
          <Rows rows={exact} />
        </div>
      )}
      {flagged && <div className="text-[11px] text-muted-foreground">{t(`${KEY}.addAnywayNote`)}</div>}
      {similar.length > 0 && (
        <div className="text-muted-foreground">
          <div className="mb-0.5">{t(`${KEY}.similar`)}</div>
          <Rows rows={similar} />
        </div>
      )}
    </div>
  )
}

function Rows({ rows }: { rows: RecordedRow[] }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  return (
    <ul className="space-y-0.5">
      {rows.map((row) => (
        <li key={row.id} className="flex justify-between gap-3">
          <span>
            {[
              showDate(row.date, dateLocale, true),
              row.description,
              t(row.status === 'posted' ? 'transactions.statusPosted' : 'transactions.statusPending'),
            ].join(' · ')}
          </span>
          <span className="tabular-nums">{mask(formatCurrency(Number(row.amount), row.currency, locale))}</span>
        </li>
      ))}
    </ul>
  )
}
