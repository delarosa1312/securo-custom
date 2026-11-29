import { Settings2 } from 'lucide-react'
import { useTranslation } from 'react-i18next'

import '@/fork/i18n'

/** The gear beside "Include estimate" that opens the estimate settings. */
export function EstimateSettingsButton({ onClick }: { onClick: () => void }) {
  const { t } = useTranslation()
  return (
    <button
      type="button"
      onClick={onClick}
      title={t('fork.discretionaryEstimate.openSettings')}
      aria-label={t('fork.discretionaryEstimate.openSettings')}
      className="inline-flex hover:text-foreground transition-colors"
      data-testid="estimate-settings-button"
    >
      <Settings2 className="h-3.5 w-3.5 opacity-70" />
    </button>
  )
}
