import { useTranslation } from 'react-i18next'

import type { ForecastExclusionState } from './use-forecast-exclusion'

/** The transaction dialog's "Leave out of forecasts" box, under "Exclude from reports". */
export function ForecastExclusionBox({ id, state }: { id: string; state: ForecastExclusionState }) {
  const { t } = useTranslation()
  return (
    <label htmlFor={`${id}-leave-out-of-forecasts`} className="flex cursor-pointer items-start gap-3 rounded-lg border border-border p-3">
      <input
        id={`${id}-leave-out-of-forecasts`}
        type="checkbox"
        className="mt-0.5 h-4 w-4 rounded border-border accent-primary"
        checked={state.checked}
        onChange={(event) => state.setChecked(event.target.checked)}
      />
      <span>
        <span className="block text-sm font-medium">{t('fork.discretionaryEstimate.mark.label')}</span>
        <span className="block text-xs text-muted-foreground">{t('fork.discretionaryEstimate.mark.hint')}</span>
      </span>
    </label>
  )
}
