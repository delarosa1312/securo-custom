import { useTranslation } from 'react-i18next'
import { cn } from '@/lib/utils'
import { TEXT_SIZES, TEXT_SIZE_PERCENT } from './text-size'
import { useTextSize } from './use-text-size'

/** Normal, Large or Larger: how big all text is, next to the light and dark choice. */
export function TextSizePicker() {
  const { t } = useTranslation()
  const { size, chooseSize } = useTextSize()
  return (
    <div className="mb-4">
      <p className="mb-1.5 text-sm font-medium">{t('fork.readability.textSize')}</p>
      <div
        role="group"
        aria-label={t('fork.readability.textSize')}
        className="grid grid-cols-3 gap-1 rounded-lg bg-muted p-1 sm:w-fit"
      >
        {TEXT_SIZES.map((choice) => (
          <button
            key={choice}
            type="button"
            data-testid={`text-size-${choice}`}
            aria-pressed={size === choice}
            onClick={() => chooseSize(choice)}
            className={cn(
              'inline-flex min-w-0 items-center justify-center gap-1.5 rounded-md px-3 py-1.5 text-sm font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring',
              size === choice ? 'bg-background text-foreground shadow-sm' : 'text-muted-foreground hover:text-foreground',
            )}
          >
            <span className="truncate">{t(`fork.readability.size.${choice}`)}</span>
            <span className="text-xs text-muted-foreground">{TEXT_SIZE_PERCENT[choice]}%</span>
          </button>
        ))}
      </div>
    </div>
  )
}
