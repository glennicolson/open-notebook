'use client'

import { useState, type ClipboardEvent } from 'react'
import { Loader2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { usePasteContent } from '@/lib/hooks/use-sources-batch'
import { useTranslation } from '@/lib/hooks/use-translation'
import { buildPastePayload } from '@/lib/utils/sources-batch'

interface PasteContentDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  notebookId: string
}

/**
 * Paste from a web page, a document or an email. The clipboard's HTML is
 * kept (headings, lists, tables and links survive); plain text is the
 * fallback, and typing into the box works too.
 */
export function PasteContentDialog({ open, onOpenChange, notebookId }: PasteContentDialogProps) {
  const { t } = useTranslation()
  const paste = usePasteContent(notebookId)
  const [html, setHtml] = useState('')
  const [text, setText] = useState('')
  const [title, setTitle] = useState('')

  const onPaste = (event: ClipboardEvent<HTMLTextAreaElement>) => {
    const pastedHtml = event.clipboardData.getData('text/html')
    const pastedText = event.clipboardData.getData('text/plain')
    if (pastedHtml.trim()) {
      // Show the readable text; send the rich version.
      event.preventDefault()
      setHtml(pastedHtml)
      setText(pastedText)
    }
  }

  const payload = buildPastePayload(html, text, title)

  const submit = () => {
    if (!payload) return
    paste.mutate(payload, {
      onSuccess: () => {
        setHtml('')
        setText('')
        setTitle('')
        onOpenChange(false)
      },
    })
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-2xl">
        <DialogHeader>
          <DialogTitle>{t('sourcesBatch.pasteTitle')}</DialogTitle>
          <DialogDescription>{t('sourcesBatch.pasteDesc')}</DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          <div className="space-y-1">
            <Label htmlFor="paste-title">{t('sourcesBatch.pasteTitleLabel')}</Label>
            <Input
              id="paste-title"
              value={title}
              placeholder={t('sourcesBatch.pasteTitlePlaceholder')}
              onChange={(event) => setTitle(event.target.value)}
            />
          </div>
          <div className="space-y-1">
            <Label htmlFor="paste-area">{t('sourcesBatch.pasteArea')}</Label>
            <Textarea
              id="paste-area"
              rows={12}
              value={text}
              placeholder={t('sourcesBatch.pastePlaceholder')}
              onPaste={onPaste}
              onChange={(event) => {
                // Typing after a rich paste edits the plain text, so drop the HTML.
                setHtml('')
                setText(event.target.value)
              }}
            />
            {html && <p className="text-xs text-muted-foreground">{t('sourcesBatch.pasteRichKept')}</p>}
          </div>
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            {t('common.cancel')}
          </Button>
          <Button type="button" onClick={submit} disabled={!payload || paste.isPending}>
            {paste.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
            {t('sourcesBatch.pasteAdd')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
