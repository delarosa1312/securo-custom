import { useTranslation } from 'react-i18next'

import { Button } from '@/components/ui/button'

const KEY = 'fork.installmentRecognition'

/** #121: the purchase total the user knows. A suggested total is only offered: it counts once the user takes it. */
export function PurchaseTotalField({
  value, onChange, suggested, money, disabled,
}: {
  value: string; onChange: (value: string) => void; suggested?: string | null; money: (value: string) => string; disabled: boolean
}) {
  const { t } = useTranslation()
  return (
    <div className="space-y-1" data-testid="recognition-purchase-total">
      <label className="flex items-center gap-2 text-sm">
        <span className="text-muted-foreground">{t(`${KEY}.purchaseTotal`)}</span>
        <input
          type="number"
          min="0"
          step="0.01"
          inputMode="decimal"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          disabled={disabled}
          placeholder={t(`${KEY}.purchaseTotalPlaceholder`)}
          className="h-8 w-32 rounded-md border bg-background px-2 text-sm tabular-nums"
        />
      </label>
      <p className="text-xs text-muted-foreground">{t(`${KEY}.purchaseTotalHelp`)}</p>
      {suggested && value !== suggested && (
        <Button type="button" size="sm" variant="outline" onClick={() => onChange(suggested)} disabled={disabled}>
          {t(`${KEY}.useSuggested`, { amount: money(suggested) })}
        </Button>
      )}
    </div>
  )
}
