import { useTranslation } from 'react-i18next'

import { provisionBlock } from './provision'

/** Fork #99: the Provision switch under "Generate automatically" in the recurring form. */
export function ProvisionField({
  checked,
  onChange,
  isExpense,
  hasCategory,
  isSplit,
  frequency,
  notSpending = false,
  includeGroup = false,
  onIncludeGroup,
}: {
  checked: boolean
  onChange: (checked: boolean) => void
  isExpense: boolean
  hasCategory: boolean
  isSplit: boolean
  frequency: string
  notSpending?: boolean
  includeGroup?: boolean
  onIncludeGroup?: (checked: boolean) => void
}) {
  const { t } = useTranslation()
  const block = provisionBlock({ isExpense, hasCategory, isSplit, frequency, notSpending })
  // A transfer or income schedule is never a provision: nothing to offer.
  if (block === 'notExpense' && !checked) return null
  return (
    <label className="flex items-start gap-2 cursor-pointer">
      <input
        type="checkbox"
        checked={checked}
        disabled={block !== null && !checked}
        onChange={(e) => onChange(e.target.checked)}
        className="h-4 w-4 mt-0.5 rounded border-border"
      />
      <span className="text-sm text-foreground">
        {t('fork.recurringProvision.switch')}
        <span className="block text-xs text-muted-foreground">{t('fork.recurringProvision.help')}</span>
        {block && (
          <span className={`block text-xs ${checked ? 'text-destructive' : 'text-muted-foreground'}`}>
            {t(`fork.recurringProvision.blocked.${block}`)}
          </span>
        )}
        {checked && onIncludeGroup && (
          <label className="mt-1 flex items-start gap-2 cursor-pointer">
            <input
              type="checkbox"
              checked={includeGroup}
              onChange={(e) => onIncludeGroup(e.target.checked)}
              className="h-4 w-4 mt-0.5 rounded border-border"
            />
            <span>
              {t('fork.recurringProvision.includeGroup')}
              <span className="block text-xs text-muted-foreground">{t('fork.recurringProvision.includeGroupHelp')}</span>
            </span>
          </label>
        )}
      </span>
    </label>
  )
}
