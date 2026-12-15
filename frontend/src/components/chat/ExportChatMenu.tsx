'use client'

import { useState } from 'react'
import { Download, FileJson, FileText, FileType, Loader2 } from 'lucide-react'
import { toast } from 'sonner'

import { Button } from '@/components/ui/button'
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuLabel,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu'
import { chatExportApi, readBlobErrorDetail, type ChatExportFormat } from '@/lib/api/chat-export'
import { useTranslation } from '@/lib/hooks/use-translation'

interface ExportChatMenuProps {
  /** Any chat session id: notebook chat, Library Chat or source chat. */
  sessionId: string | null | undefined
  disabled?: boolean
}

/** Dropdown that downloads the chat session as Markdown, JSON or PDF. */
export function ExportChatMenu({ sessionId, disabled = false }: ExportChatMenuProps) {
  const { t } = useTranslation()
  const [pending, setPending] = useState<ChatExportFormat | null>(null)

  const handleExport = async (format: ChatExportFormat) => {
    if (!sessionId || pending) return
    setPending(format)
    try {
      await chatExportApi.downloadSession(sessionId, format)
      toast.success(t('chatFeatures.exportChat.success'))
    } catch (error) {
      const detail = await readBlobErrorDetail(error)
      toast.error(t('chatFeatures.exportChat.failed'), detail ? { description: detail } : undefined)
    } finally {
      setPending(null)
    }
  }

  const label = t('chatFeatures.exportChat.label')

  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <Button
          variant="ghost"
          size="sm"
          aria-label={label}
          title={label}
          disabled={disabled || !sessionId || pending !== null}
        >
          {pending ? (
            <Loader2 className="size-4 animate-spin" aria-hidden="true" />
          ) : (
            <Download className="size-4" aria-hidden="true" />
          )}
          <span className="sr-only @md:not-sr-only">{t('chatFeatures.exportChat.button')}</span>
        </Button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        <DropdownMenuLabel className="text-xs text-muted-foreground">{label}</DropdownMenuLabel>
        <DropdownMenuSeparator />
        <DropdownMenuItem onSelect={() => void handleExport('markdown')}>
          <FileText className="size-4" aria-hidden="true" />
          {t('chatFeatures.exportChat.markdown')}
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => void handleExport('json')}>
          <FileJson className="size-4" aria-hidden="true" />
          {t('chatFeatures.exportChat.json')}
        </DropdownMenuItem>
        <DropdownMenuItem onSelect={() => void handleExport('pdf')}>
          <FileType className="size-4" aria-hidden="true" />
          {t('chatFeatures.exportChat.pdf')}
        </DropdownMenuItem>
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

export default ExportChatMenu
