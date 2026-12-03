import { useState } from 'react'
import { SlidersHorizontal } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import { toast } from 'sonner'
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover'
import { useAuth } from '@/contexts/auth-context'
import { auth as authApi } from '@/lib/api'
import {
  FIELD_MODES,
  FIELD_PREFERENCE_KEY,
  OPTIONAL_FIELDS,
  readFieldModes,
  type FieldMode,
  type OptionalField,
} from './field-visibility'

/**
 * "Fields shown" inside the More section: which optional parts of the dialog start open, folded or out of
 * ordinary entry. Saved on the user's preferences right away, so the dialog follows at once.
 */
export function FieldSettings() {
  const { t } = useTranslation()
  const { user, updateUser } = useAuth()
  const [saving, setSaving] = useState(false)
  const modes = readFieldModes(user?.preferences as Record<string, unknown> | undefined)

  const change = async (field: OptionalField, mode: FieldMode) => {
    setSaving(true)
    try {
      // Read the preferences fresh so another tab's change is not overwritten with a stale copy.
      const fresh = await authApi.me()
      const stored = ((fresh.preferences ?? {}) as Record<string, unknown>)[FIELD_PREFERENCE_KEY] as Record<string, FieldMode> | undefined
      const updated = await authApi.updateMe({
        preferences: { ...(fresh.preferences ?? {}), [FIELD_PREFERENCE_KEY]: { ...(stored ?? {}), [field]: mode } },
      } as Parameters<typeof authApi.updateMe>[0])
      updateUser(updated)
    } catch {
      toast.error(t('common.error'))
    } finally {
      setSaving(false)
    }
  }

  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          data-testid="field-settings"
          className="inline-flex items-center gap-1.5 rounded-md px-2 py-1 text-xs text-muted-foreground outline-none hover:bg-muted hover:text-foreground focus-visible:ring-2 focus-visible:ring-ring"
        >
          <SlidersHorizontal size={14} />
          {t('fork.transactionEntry.fields.title')}
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="w-72 space-y-3">
        <p className="text-xs text-muted-foreground">{t('fork.transactionEntry.fields.hint')}</p>
        {OPTIONAL_FIELDS.map((field) => (
          <div key={field} className="flex items-center justify-between gap-3">
            <label htmlFor={`field-mode-${field}`} className="text-sm">
              {t(`fork.transactionEntry.fields.${field}`)}
            </label>
            <select
              id={`field-mode-${field}`}
              value={modes[field]}
              disabled={saving}
              onChange={(e) => void change(field, e.target.value as FieldMode)}
              className="rounded-md border border-border bg-card px-2 py-1 text-sm"
            >
              {FIELD_MODES.map((mode) => (
                <option key={mode} value={mode}>
                  {t(`fork.transactionEntry.fields.mode.${mode}`)}
                </option>
              ))}
            </select>
          </div>
        ))}
      </PopoverContent>
    </Popover>
  )
}
