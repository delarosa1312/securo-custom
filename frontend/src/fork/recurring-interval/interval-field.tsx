import { useState } from 'react'
import { useTranslation } from 'react-i18next'

import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'

import { MAX_INTERVAL, unitKey } from './interval'

/** Fork #88: "Repeat every [N] years" under the frequency; 1 is every period, as upstream. */
export function IntervalField({
  frequency,
  value,
  onChange,
}: {
  frequency: string
  value: number
  onChange: (value: number) => void
}) {
  const { t } = useTranslation()
  // The box may be empty while the user retypes; the saved value stays the last whole number in range.
  const [text, setText] = useState(String(value))
  const [shown, setShown] = useState(value)
  if (shown !== value) {
    setShown(value)
    if (Number(text) !== value) setText(String(value))
  }
  return (
    <div className="space-y-2">
      <Label htmlFor="recurring-interval">{t('fork.recurringInterval.label')}</Label>
      <div className="flex items-center gap-2">
        <Input
          id="recurring-interval"
          type="number"
          min={1}
          max={MAX_INTERVAL}
          step={1}
          className="w-20"
          value={text}
          onChange={(e) => {
            const raw = e.target.value
            const parsed = Math.trunc(Number(raw))
            if (raw === '' || !Number.isFinite(parsed)) {
              setText(raw)
              return
            }
            const next = Math.min(MAX_INTERVAL, Math.max(1, parsed))
            setText(next === parsed ? raw : String(next))
            onChange(next)
          }}
          onBlur={() => setText(String(value))}
          data-testid="recurring-interval"
        />
        <span className="text-sm text-muted-foreground">
          {t(`fork.recurringInterval.unit.${unitKey(frequency)}`, { count: value })}
        </span>
      </div>
    </div>
  )
}
