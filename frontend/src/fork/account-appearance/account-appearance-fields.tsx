import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { Check, RotateCcw } from 'lucide-react'

import { AccountIcon } from '@/components/account-icon'
import { IconPicker } from '@/components/icon-picker'
import { Label } from '@/components/ui/label'
import { cn } from '@/lib/utils'

import { ACCOUNT_COLORS, DEFAULT_ACCOUNT_COLOR } from './palette'

export interface AccountAppearance {
  icon: string | null
  color: string | null
}

/**
 * Fork #119: the account form's icon and colour. The tile shown is the one the account will have everywhere;
 * "Use the default" clears both so the account falls back to its logo or type icon.
 */
export function AccountAppearanceFields({
  type,
  logoUrl,
  value,
  onChange,
}: {
  type: string
  /** A bank logo wins everywhere, so the preview shows it and says so. */
  logoUrl?: string | null
  value: AccountAppearance
  onChange: (next: AccountAppearance) => void
}) {
  const { t } = useTranslation()
  const [pickerOpen, setPickerOpen] = useState(false)
  const isDefault = !value.icon && !value.color
  return (
    <div className="space-y-3" data-testid="account-appearance">
      <div className="flex items-center justify-between gap-2">
        <Label>{t('fork.accountAppearance.title')}</Label>
        {!isDefault && (
          <button
            type="button"
            className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
            onClick={() => onChange({ icon: null, color: null })}
          >
            <RotateCcw size={12} aria-hidden />
            {t('fork.accountAppearance.useDefault')}
          </button>
        )}
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <AccountIcon account={{ type, institution_logo_url: logoUrl, icon: value.icon, color: value.color }} size="lg" />
        <div role="radiogroup" aria-label={t('fork.accountAppearance.color')} className="flex flex-wrap gap-1.5">
          {ACCOUNT_COLORS.map(({ hex, name }) => {
            const selected = value.color?.toUpperCase() === hex
            return (
              <button
                key={hex}
                type="button"
                role="radio"
                aria-checked={selected}
                aria-label={t(`fork.accountAppearance.colors.${name}`)}
                onClick={() => onChange({ ...value, color: hex })}
                className={cn(
                  'flex size-6 items-center justify-center rounded-full text-white focus-visible:outline-2 focus-visible:outline-ring',
                  selected && 'ring-2 ring-primary ring-offset-2',
                )}
                style={{ backgroundColor: hex }}
              >
                {selected && <Check size={12} aria-hidden />}
              </button>
            )
          })}
        </div>
      </div>
      {logoUrl && <p className="text-xs text-muted-foreground">{t('fork.accountAppearance.logoWins')}</p>}
      <button
        type="button"
        className="text-xs font-medium text-primary hover:underline"
        aria-expanded={pickerOpen}
        onClick={() => setPickerOpen((v) => !v)}
      >
        {t(pickerOpen ? 'fork.accountAppearance.hideIcons' : 'fork.accountAppearance.chooseIcon')}
      </button>
      {pickerOpen && (
        <IconPicker
          value={value.icon ?? ''}
          color={value.color ?? DEFAULT_ACCOUNT_COLOR}
          onChange={(icon) => onChange({ ...value, icon })}
        />
      )}
    </div>
  )
}
