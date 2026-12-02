import { useState } from 'react'
import { useTranslation } from 'react-i18next'
import { ListChecks } from 'lucide-react'

import { Button } from '@/components/ui/button'

import '@/fork/i18n'

import { RecognitionDialog } from './recognition-dialog'

/** Fork #28: the Import page's "Recognize installments", beside its title. */
export function RecognizeInstallmentsButton() {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  return (
    <>
      <Button variant="outline" size="sm" onClick={() => setOpen(true)}>
        <ListChecks className="h-4 w-4 mr-1.5" />
        {t('fork.installmentRecognition.open')}
      </Button>
      <RecognitionDialog open={open} onOpenChange={setOpen} />
    </>
  )
}
