'use client'

import { useState } from 'react'
import { SlidersHorizontal } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip'
import { useTranslation } from '@/lib/hooks/use-translation'

import { NotebookChatSettingsDialog } from './NotebookChatSettingsDialog'

export interface NotebookChatSettingsButtonProps {
  notebookId: string
}

/** Small icon button for the chat header that opens the notebook's chat settings. */
export function NotebookChatSettingsButton({ notebookId }: NotebookChatSettingsButtonProps) {
  const { t } = useTranslation()
  const [open, setOpen] = useState(false)
  const label = t('chatFeatures.notebookSettings.openButton')

  return (
    <>
      <Tooltip>
        <TooltipTrigger asChild>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="size-8"
            aria-label={label}
            onClick={() => setOpen(true)}
          >
            <SlidersHorizontal className="size-4" aria-hidden="true" />
          </Button>
        </TooltipTrigger>
        <TooltipContent>{label}</TooltipContent>
      </Tooltip>
      <NotebookChatSettingsDialog notebookId={notebookId} open={open} onOpenChange={setOpen} />
    </>
  )
}
