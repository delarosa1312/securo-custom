// Fork #98: back to the current month from any other: beside the month picker from `sm` up, inside it on a phone
// (the header row has no room left at 390px).
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { currentMonth } from '@/lib/month-utils'
import { cn } from '@/lib/utils'

export function ThisMonthButton({ month, onSelect, className }: { month: string; onSelect: (month: string) => void; className?: string }) {
  const { t } = useTranslation()
  const now = currentMonth()
  if (month === now) return null
  return (
    <Button variant="outline" size="sm" className={cn('h-8', className)} onClick={() => onSelect(now)}>
      {t('fork.dashboardViews.thisMonth')}
    </Button>
  )
}
