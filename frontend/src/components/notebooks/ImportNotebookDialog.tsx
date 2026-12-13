'use client'

import { useId, useState } from 'react'
import { useRouter } from 'next/navigation'
import { Loader2 } from 'lucide-react'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { useImportNotebook } from '@/lib/hooks/use-portability'
import { useTranslation } from '@/lib/hooks/use-translation'
import { getApiErrorMessage } from '@/lib/utils/error-handler'
import { NotebookImportResponse } from '@/lib/types/portability'

interface ImportNotebookDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
}

export function ImportNotebookDialog({ open, onOpenChange }: ImportNotebookDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-[520px]">
        {/* Mounted per opening, so the form and its result start clean. */}
        {open && <ImportNotebookForm onClose={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}

function ImportNotebookForm({ onClose }: { onClose: () => void }) {
  const { t } = useTranslation()
  const router = useRouter()
  const fileId = useId()
  const nameId = useId()
  const [file, setFile] = useState<File | null>(null)
  const [name, setName] = useState('')
  const [error, setError] = useState<string | null>(null)
  const [result, setResult] = useState<NotebookImportResponse | null>(null)
  const importNotebook = useImportNotebook()

  const handleSubmit = (event: React.FormEvent) => {
    event.preventDefault()
    if (!file || importNotebook.isPending) return
    setError(null)
    importNotebook.mutate(
      { file, name: name.trim() || undefined },
      {
        onSuccess: (data) => setResult(data),
        onError: (err: unknown) =>
          setError(getApiErrorMessage(err, (key) => t(key), 'portability.importFailed')),
      }
    )
  }

  if (result) {
    const inBackground = result.queued_for_embedding + result.queued_for_processing
    return (
      <>
        <DialogHeader>
          <DialogTitle>{t('portability.importDone')}</DialogTitle>
          <DialogDescription className="break-words">
            {t('common.notebookLabel', { name: result.notebook_name })}
          </DialogDescription>
        </DialogHeader>
        <div className="space-y-2 text-sm" data-testid="import-result">
          <p>
            {t('portability.importCounts', {
              sources: result.sources,
              notes: result.notes,
              insights: result.insights,
              chats: result.chat_sessions,
              files: result.files,
            })}
          </p>
          {inBackground > 0 && (
            <p className="text-muted-foreground">
              {t('portability.importQueued', { count: inBackground })}
            </p>
          )}
          {result.skipped.length > 0 && (
            <div className="rounded-md border p-3">
              <p className="font-medium">{t('portability.importSkipped')}</p>
              <ul className="mt-1 max-h-32 list-disc space-y-1 overflow-y-auto pl-5 break-all">
                {result.skipped.map((item, index) => (
                  <li key={index}>{item}</li>
                ))}
              </ul>
            </div>
          )}
          {result.warnings.length > 0 && (
            <div className="rounded-md border bg-warn-tint p-3">
              <p className="font-medium">{t('common.warning')}</p>
              <ul className="mt-1 max-h-32 list-disc space-y-1 overflow-y-auto pl-5">
                {result.warnings.map((warning, index) => (
                  <li key={index}>{warning}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
        <DialogFooter className="gap-2 sm:gap-0">
          <Button variant="outline" onClick={onClose}>
            {t('common.close')}
          </Button>
          <Button
            onClick={() => {
              onClose()
              router.push(`/notebooks/${encodeURIComponent(result.notebook_id)}`)
            }}
          >
            {t('portability.openNotebook')}
          </Button>
        </DialogFooter>
      </>
    )
  }

  return (
    <>
      <DialogHeader>
        <DialogTitle>{t('portability.importTitle')}</DialogTitle>
        <DialogDescription>{t('portability.importDesc')}</DialogDescription>
      </DialogHeader>
      <form onSubmit={handleSubmit} className="space-y-4">
        <div className="space-y-2">
          <Label htmlFor={fileId}>{t('portability.importFile')}</Label>
          <Input
            id={fileId}
            type="file"
            accept=".zip,application/zip,application/x-zip-compressed"
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null)
              setError(null)
            }}
            disabled={importNotebook.isPending}
          />
        </div>
        <div className="space-y-2">
          <Label htmlFor={nameId}>{t('portability.importName')}</Label>
          <Input
            id={nameId}
            value={name}
            onChange={(event) => setName(event.target.value)}
            placeholder={t('portability.importNamePlaceholder')}
            autoComplete="off"
            maxLength={200}
            disabled={importNotebook.isPending}
          />
        </div>
        <p className="text-xs text-muted-foreground">{t('portability.importEmbeddingNote')}</p>
        {error && (
          <p className="text-sm text-destructive" role="alert">{error}</p>
        )}
        <DialogFooter className="gap-2 sm:gap-0">
          <Button type="button" variant="outline" onClick={onClose} disabled={importNotebook.isPending}>
            {t('common.cancel')}
          </Button>
          <Button type="submit" disabled={!file || importNotebook.isPending}>
            {importNotebook.isPending ? (
              <>
                <Loader2 className="h-4 w-4 mr-2 animate-spin" aria-hidden />
                {t('common.processing')}
              </>
            ) : (
              t('portability.importAction')
            )}
          </Button>
        </DialogFooter>
      </form>
    </>
  )
}
