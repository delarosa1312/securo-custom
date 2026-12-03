import { useState } from 'react'
import { useMutation, useQuery } from '@tanstack/react-query'
import { useTranslation } from 'react-i18next'
import { MoreHorizontal } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import { DatePickerInput } from '@/components/ui/date-picker-input'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { useDateLocale, useDisplayLocale } from '@/hooks/use-display-locale'
import { usePrivacyMode } from '@/hooks/use-privacy-mode'
import { categories as categoriesApi, categoryGroups as categoryGroupsApi, accounts as accountsApi, recurring as recurringApi } from '@/lib/api'
import { extractApiError } from '@/lib/api-errors'
import { formatCurrency } from '@/lib/format'
import { RecurringForm } from '@/pages/recurring'
import type { RecurringTransaction, Transaction } from '@/types'
import type { LifecycleRecurring } from '@/fork/recurring-lifecycle/edit-scope'
import { showDate, useRefreshAfterLifecycle } from '@/fork/recurring-lifecycle/format'

import { actionsFor, type LedgerAction } from './actions'
import { ledgerApi } from './api'
import type { LedgerRow } from './types'

export function LedgerRowMenu({ row, canWrite, onAction }: { row: LedgerRow; canWrite: boolean; onAction: (a: LedgerAction) => void }) {
  const { t } = useTranslation()
  const actions = actionsFor(row, canWrite)
  if (!actions.length) return null
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          className="rounded-md p-1.5 text-muted-foreground transition-colors hover:bg-primary/5 hover:text-primary"
          aria-label={t('fork.ledger.menu.label', { description: row.description })}
          title={t('fork.ledger.menu.label', { description: row.description })}
          data-testid="ledger-row-menu"
        >
          <MoreHorizontal size={14} />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {actions.map((action) => (
          <span key={action}>
            {action === 'delete' && <DropdownMenuSeparator />}
            <DropdownMenuItem
              onSelect={() => onAction(action)}
              variant={action === 'delete' ? 'destructive' : 'default'}
              data-testid={`ledger-menu-${action}`}
            >
              {t(`fork.ledger.menu.${action}`)}
            </DropdownMenuItem>
          </span>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/** D-036: Confirm asks the day it was paid (today unless changed) and shows the day it was expected. */
export function ConfirmPaidDialog({ row, today, onClose }: { row: LedgerRow | null; today: string; onClose: () => void }) {
  return (
    <Dialog open={Boolean(row)} onOpenChange={(open) => { if (!open) onClose() }}>
      <DialogContent className="sm:max-w-md" data-testid="ledger-confirm-dialog">
        {row && <ConfirmPaidForm key={row.key} row={row} today={today} onClose={onClose} />}
      </DialogContent>
    </Dialog>
  )
}

function ConfirmPaidForm({ row, today, onClose }: { row: LedgerRow; today: string; onClose: () => void }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  const refresh = useRefreshAfterLifecycle()
  const [paidOn, setPaidOn] = useState(today)
  const expected = row.due_date ?? row.transaction?.date ?? row.date
  const confirm = useMutation({
    mutationFn: () => ledgerApi.confirm(row.transaction_id ?? '', paidOn, row.transaction?.transfer_pair_id),
    onSuccess: () => {
      refresh()
      toast.success(t('fork.ledger.confirm.done'))
      onClose()
    },
    onError: (err) => toast.error(extractApiError(err, t('common.error'))),
  })
  return (
    <>
      <DialogHeader>
        <DialogTitle>{t('fork.ledger.confirm.title')}</DialogTitle>
        <DialogDescription>
          {t('fork.ledger.confirm.body', {
            description: row.description,
            amount: mask(formatCurrency(Number(row.amount), row.currency, locale)),
          })}
        </DialogDescription>
      </DialogHeader>
      <div className="grid gap-3 text-sm">
        <p data-testid="ledger-confirm-expected">
          <span className="text-muted-foreground">{t('fork.ledger.confirm.expected')}: </span>
          {showDate(expected, dateLocale, true)}
        </p>
        <label className="grid gap-1" id="ledger-paid-on-label">
          <span className="text-muted-foreground">{t('fork.ledger.confirm.paidOn')}</span>
          <DatePickerInput value={paidOn} onChange={setPaidOn} labelledBy="ledger-paid-on-label" />
        </label>
      </div>
      <DialogFooter>
        <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
        <Button onClick={() => confirm.mutate()} disabled={!paidOn || confirm.isPending} data-testid="ledger-confirm-submit">
          {t('fork.ledger.confirm.submit')}
        </Button>
      </DialogFooter>
    </>
  )
}

/** Safe delete: say what goes before it goes; an installment asks its scope in the page's own dialog. */
export function DeleteDialog({ row, onClose, onDelete }: { row: LedgerRow | null; onClose: () => void; onDelete: (tx: Transaction) => void }) {
  const { t } = useTranslation()
  const locale = useDisplayLocale()
  const dateLocale = useDateLocale()
  const { mask } = usePrivacyMode()
  return (
    <Dialog open={Boolean(row)} onOpenChange={(open) => { if (!open) onClose() }}>
      <DialogContent className="sm:max-w-md" data-testid="ledger-delete-dialog">
        {row && (
          <>
            <DialogHeader>
              <DialogTitle>{t('fork.ledger.delete.title')}</DialogTitle>
              <DialogDescription>
                {t('fork.ledger.delete.body', {
                  description: row.description,
                  date: showDate(row.transaction?.date ?? row.date, dateLocale, true),
                  amount: mask(formatCurrency(Number(row.amount), row.currency, locale)),
                })}
              </DialogDescription>
            </DialogHeader>
            <DialogFooter>
              <Button variant="outline" onClick={onClose}>{t('common.cancel')}</Button>
              <Button
                variant="destructive"
                data-testid="ledger-delete-submit"
                onClick={() => {
                  if (row.transaction) onDelete(row.transaction)
                  onClose()
                }}
              >
                {t('fork.ledger.delete.submit')}
              </Button>
            </DialogFooter>
          </>
        )}
      </DialogContent>
    </Dialog>
  )
}

/** "Change from here": the Recurring page's own form; Save asks "Apply the change from when?" (Q16). */
export function ChangeScheduleDialog({
  schedule,
  onClose,
  askScope,
}: {
  schedule: LifecycleRecurring | null
  onClose: () => void
  askScope: (rt: LifecycleRecurring, data: Partial<RecurringTransaction>) => boolean
}) {
  const { t } = useTranslation()
  const refresh = useRefreshAfterLifecycle()
  const { data: categories = [] } = useQuery({ queryKey: ['categories'], queryFn: categoriesApi.list })
  const { data: groups = [] } = useQuery({ queryKey: ['categoryGroups'], queryFn: categoryGroupsApi.list })
  const { data: accounts = [] } = useQuery({ queryKey: ['accounts'], queryFn: () => accountsApi.list() })
  const update = useMutation({
    mutationFn: (data: Partial<RecurringTransaction>) => recurringApi.update(schedule?.id ?? '', data),
    onSuccess: () => {
      refresh()
      toast.success(t('recurring.updated'))
      onClose()
    },
    onError: (err) => toast.error(extractApiError(err, t('common.error'))),
  })
  return (
    <Dialog open={Boolean(schedule)} onOpenChange={(open) => { if (!open) onClose() }}>
      <DialogContent data-testid="ledger-change-dialog">
        <DialogHeader>
          <DialogTitle>{t('recurring.edit')}</DialogTitle>
        </DialogHeader>
        {schedule && (
          <RecurringForm
            key={`${schedule.id}-${schedule.next_occurrence}`}
            recurring={schedule as RecurringTransaction}
            categories={categories}
            categoryGroups={groups}
            currentCategory={categories.find((c) => c.id === schedule.category_id)}
            accounts={accounts}
            onSave={(data) => {
              if (askScope(schedule, data)) return
              update.mutate(data)
            }}
            onCancel={onClose}
            loading={update.isPending}
          />
        )}
      </DialogContent>
    </Dialog>
  )
}
