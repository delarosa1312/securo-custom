import { useTranslation } from 'react-i18next'

export function UnusedFilterToggle(
  { unusedOnly, onChange, count }: { unusedOnly: boolean; onChange: (value: boolean) => void; count: number },
) {
  const { t } = useTranslation()
  return (
    <button
      type="button"
      aria-pressed={unusedOnly}
      className={`text-xs transition-colors ${unusedOnly ? 'text-foreground font-medium' : 'text-muted-foreground hover:text-foreground'}`}
      onClick={() => onChange(!unusedOnly)}
      title={t('fork.categoryManagement.unusedHint')}
    >
      {unusedOnly
        ? t('fork.categoryManagement.unusedOn', { count })
        : t('fork.categoryManagement.unused')}
    </button>
  )
}
