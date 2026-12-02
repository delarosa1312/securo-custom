// Fork #98: back to the current month from any other, beside the dashboard's month picker.
import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'
import { currentMonth } from '@/lib/month-utils'

export function ThisMonthButton({ month, onSelect }: { month: string; onSelect: (month: string) => void }) {
  const { t } = useTranslation()
  const now = currentMonth()
  if (month === now) return null
  return (
    <Button variant="outline" size="sm" className="h-8" onClick={() => onSelect(now)}>
      {t('fork.dashboardViews.thisMonth')}
    </Button>
  )
}
