import { useTranslation } from 'react-i18next'

/** Fork #99: "Provision" beside the description of a provision in the Recurring list. */
export function ProvisionBadge() {
  const { t } = useTranslation()
  return (
    <span
      className="text-[11px] font-semibold px-2 py-0.5 rounded-full border bg-sky-50 text-sky-700 border-sky-100 dark:bg-sky-950 dark:text-sky-300 dark:border-sky-900"
      title={t('fork.recurringProvision.badgeHelp')}
    >
      {t('fork.recurringProvision.badge')}
    </span>
  )
}
