import { ChevronUp, Plus } from 'lucide-react'
import { useTranslation } from 'react-i18next'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { KIND_ICON, KIND_TEXT_CLASS } from '@/fork/readability/kind-style' // fork #146
import type { CreateKind } from './create-events'

const KINDS: CreateKind[] = ['expense', 'income', 'transfer']

/**
 * The global create action: a floating split button at the bottom end. The main part opens the dialog as an
 * expense; the arrow opens a click menu (never hover) with Expense, Income and Transfer. It sits under the
 * dialogs and the pages' fixed bottom bars (z-30), and clears the phone's safe area.
 */
export function CreateFab({ onCreate }: { onCreate: (kind: CreateKind) => void }) {
  const { t } = useTranslation()
  return (
    <div
      data-testid="create-fab"
      className="fixed end-4 z-30 flex items-stretch rounded-full bg-primary text-primary-foreground shadow-lg bottom-[max(1rem,env(safe-area-inset-bottom))] lg:end-6 lg:bottom-6"
    >
      <button
        type="button"
        onClick={() => onCreate('expense')}
        aria-label={t('fork.transactionEntry.create')}
        title={t('fork.transactionEntry.create')}
        data-testid="create-fab-main"
        className="flex h-12 items-center gap-2 rounded-s-full ps-4 pe-3 text-sm font-medium outline-none hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
      >
        <Plus size={18} />
        <span className="max-sm:sr-only">{t('fork.transactionEntry.create')}</span>
      </button>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label={t('fork.transactionEntry.menu')}
            title={t('fork.transactionEntry.menu')}
            data-testid="create-fab-menu"
            className="flex h-12 w-10 items-center justify-center rounded-e-full border-s border-primary-foreground/25 outline-none hover:bg-primary/90 focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2"
          >
            <ChevronUp size={16} />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" side="top" className="min-w-40">
          {KINDS.map(kind => {
            const Icon = KIND_ICON[kind]
            return (
            <DropdownMenuItem key={kind} onSelect={() => onCreate(kind)} data-testid={`create-fab-${kind}`} className={`font-medium ${KIND_TEXT_CLASS[kind]}`}>
              <Icon size={16} className="text-current" />
              {t(`fork.transactionEntry.kind.${kind}`)}
            </DropdownMenuItem>
            )
          })}
        </DropdownMenuContent>
      </DropdownMenu>
    </div>
  )
}
