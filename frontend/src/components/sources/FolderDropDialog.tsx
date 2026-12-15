'use client'

import { useCallback, useRef, useState, type DragEvent } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { FolderUp, Loader2 } from 'lucide-react'

import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Progress } from '@/components/ui/progress'
import { QUERY_KEYS } from '@/lib/api/query-client'
import { tagsApi } from '@/lib/api/organization'
import { sourcesApi } from '@/lib/api/sources'
import { TAG_KEYS } from '@/lib/hooks/use-tags'
import { useTranslation } from '@/lib/hooks/use-translation'
import { cn } from '@/lib/utils'
import {
  MAX_FOLDER_FILES,
  collectDroppedFiles,
  folderTagsFor,
  isSupportedUpload,
  type DroppedEntry,
  type DroppedFile,
} from '@/lib/utils/sources-batch'

interface FolderDropDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  notebookId: string
}

type UploadProgress = { done: number; total: number; failed: string[]; skipped: string[] }

/** Files picked with a folder input carry their path in `webkitRelativePath`. */
function filesFromInput(list: FileList): { files: DroppedFile[]; skipped: string[] } {
  const files: DroppedFile[] = []
  const skipped: string[] = []
  for (const file of Array.from(list)) {
    const path = file.webkitRelativePath || file.name
    if (path.split('/').some((part) => part.startsWith('.'))) continue
    if (!isSupportedUpload(file.name) || files.length >= MAX_FOLDER_FILES) skipped.push(path)
    else files.push({ file, path })
  }
  return { files, skipped }
}

/**
 * Drop a folder (or pick one) to add every supported file in it as a source.
 * Each source is tagged with its folders, e.g. "Research" and
 * "Research/2024" for Research/2024/paper.pdf.
 */
export function FolderDropDialog({ open, onOpenChange, notebookId }: FolderDropDialogProps) {
  const { t } = useTranslation()
  const queryClient = useQueryClient()
  const [dragging, setDragging] = useState(false)
  const [running, setRunning] = useState(false)
  const [progress, setProgress] = useState<UploadProgress | null>(null)
  const inputRef = useRef<HTMLInputElement | null>(null)

  // React has no prop for the folder picker; set the attribute on mount.
  const attachInput = useCallback((node: HTMLInputElement | null) => {
    node?.setAttribute('webkitdirectory', '')
    inputRef.current = node
  }, [])

  const upload = useCallback(
    async ({ files, skipped }: { files: DroppedFile[]; skipped: string[] }) => {
      setRunning(true)
      const state: UploadProgress = { done: 0, total: files.length, failed: [], skipped }
      setProgress({ ...state })
      for (const { file, path } of files) {
        try {
          const source = await sourcesApi.upload(file, notebookId)
          const tags = folderTagsFor(path)
          if (tags.length > 0 && source?.id) await tagsApi.setForItem(source.id, tags)
        } catch {
          state.failed.push(path)
        }
        state.done += 1
        setProgress({ ...state, failed: [...state.failed] })
      }
      setRunning(false)
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.sources(notebookId) })
      queryClient.invalidateQueries({ queryKey: QUERY_KEYS.sourcesInfinite(notebookId) })
      queryClient.invalidateQueries({ queryKey: TAG_KEYS.all })
    },
    [notebookId, queryClient]
  )

  const onDrop = async (event: DragEvent<HTMLDivElement>) => {
    event.preventDefault()
    setDragging(false)
    if (running) return
    // Entries must be taken while the event is live.
    const entries = Array.from(event.dataTransfer.items ?? [])
      .map((item) => item.webkitGetAsEntry?.() as DroppedEntry | null)
      .filter((entry): entry is DroppedEntry => !!entry)
    if (entries.length === 0) return
    await upload(await collectDroppedFiles(entries))
  }

  const percent = progress && progress.total > 0 ? Math.round((progress.done / progress.total) * 100) : 0

  return (
    <Dialog open={open} onOpenChange={(next) => !running && onOpenChange(next)}>
      <DialogContent className="max-w-lg">
        <DialogHeader>
          <DialogTitle>{t('sourcesBatch.folderTitle')}</DialogTitle>
          <DialogDescription>{t('sourcesBatch.folderDesc')}</DialogDescription>
        </DialogHeader>

        <div
          data-testid="folder-drop-zone"
          onDragOver={(event) => {
            event.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={onDrop}
          className={cn(
            'flex flex-col items-center justify-center gap-3 rounded-md border-2 border-dashed p-8 text-center',
            dragging ? 'border-primary bg-fern-tint' : 'border-border'
          )}
        >
          <FolderUp className="h-8 w-8 text-muted-foreground" />
          <p className="text-sm">{t('sourcesBatch.folderDrop')}</p>
          <p className="text-xs text-muted-foreground">
            {t('sourcesBatch.folderLimit', { count: MAX_FOLDER_FILES })}
          </p>
          <input
            ref={attachInput}
            type="file"
            multiple
            className="hidden"
            data-testid="folder-input"
            onChange={(event) => {
              if (event.target.files && event.target.files.length > 0) {
                void upload(filesFromInput(event.target.files))
              }
              event.target.value = ''
            }}
          />
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={running}
            onClick={() => inputRef.current?.click()}
          >
            {t('sourcesBatch.folderPick')}
          </Button>
        </div>

        {progress && (
          <div className="space-y-2 text-sm" data-testid="folder-progress">
            <Progress value={percent} />
            <p className="text-muted-foreground">
              {running ? <Loader2 className="mr-1 inline h-3 w-3 animate-spin" /> : null}
              {t('sourcesBatch.folderProgress', { done: progress.done, total: progress.total })}
            </p>
            {progress.skipped.length > 0 && (
              <p className="text-xs text-muted-foreground">
                {t('sourcesBatch.folderSkipped', { count: progress.skipped.length })}
              </p>
            )}
            {progress.failed.length > 0 && (
              <div className="text-xs text-destructive">
                <p>{t('sourcesBatch.folderFailed', { count: progress.failed.length })}</p>
                <ul className="max-h-24 list-disc overflow-y-auto pl-5">
                  {progress.failed.map((path) => (
                    <li key={path}>{path}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)} disabled={running}>
            {t('common.close')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
