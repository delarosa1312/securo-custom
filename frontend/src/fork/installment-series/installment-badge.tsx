// Fork #26 (Q42): the n/N badge of a parcel opens the list of its purchase. Same look as the badge it replaces.
import { type SyntheticEvent, useState } from 'react'
import { useTranslation } from 'react-i18next'

import { cn } from '@/lib/utils'
import type { Transaction } from '@/types'

import { InstallmentSeriesDialog } from './installment-series-dialog'

type Parcel = Pick<
  Transaction,
  'id' | 'description' | 'currency' | 'installment_number' | 'total_installments' | 'installment_total_amount'
>

const stop = (event: SyntheticEvent) => event.stopPropagation()

export function InstallmentBadge({
  tx,
  className,
  title,
  onOpenParcel,
}: {
  tx: Parcel
  className?: string
  title?: string
  onOpenParcel?: (tx: Transaction) => void
}) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  if (tx.installment_number == null || tx.total_installments == null) return null
  return (
    <>
      <button
        type="button"
        // The ::after widens the tap target past the small pill without moving the row's layout.
        className={cn(
          className,
          'relative cursor-pointer hover:brightness-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
          'after:absolute after:-inset-x-1.5 after:-inset-y-2 after:content-[""]',
        )}
        title={title}
        // Starts with what the pill shows, so a screen reader and voice control find it by its text.
        aria-label={t('fork.installmentSeries.open', {
          position: `${tx.installment_number}/${tx.total_installments}`,
          count: tx.total_installments,
        })}
        onClick={(event) => {
          // The badge sits on a clickable row: open the list, not the row.
          event.stopPropagation()
          setOpen(true)
        }}
      >
        {tx.installment_number}/{tx.total_installments}
      </button>
      {open && (
        // The dialog renders in a portal, but React sends its events up to the row that holds the badge: a click
        // would open that row, a right-click or long-press its context menu.
        <span
          className="contents"
          onClick={stop}
          onDoubleClick={stop}
          onContextMenu={stop}
          onPointerDown={stop}
          onPointerUp={stop}
          onPointerMove={stop}
          onPointerCancel={stop}
        >
          <InstallmentSeriesDialog
            from={tx}
            onClose={() => setOpen(false)}
            onOpenParcel={
              onOpenParcel
                ? (row) => {
                    setOpen(false)
                    onOpenParcel(row)
                  }
                : undefined
            }
          />
        </span>
      )}
    </>
  )
}
