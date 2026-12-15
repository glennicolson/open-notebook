'use client'

import { useRef, useState } from 'react'
import Link from 'next/link'
import { Archive, Loader2, Upload } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import type { TakeoutResult } from '@/lib/api/sources-batch'
import { useImportTakeout } from '@/lib/hooks/use-sources-batch'
import { useTranslation } from '@/lib/hooks/use-translation'

/** Import a Google Takeout zip of NotebookLM notebooks. */
export function TakeoutImportCard() {
  const { t } = useTranslation()
  const importTakeout = useImportTakeout()
  const inputRef = useRef<HTMLInputElement>(null)
  const [file, setFile] = useState<File | null>(null)
  const [result, setResult] = useState<TakeoutResult | null>(null)

  const start = () => {
    if (!file) return
    setResult(null)
    importTakeout.mutate(file, {
      onSuccess: (data) => {
        setResult(data)
        setFile(null)
        if (inputRef.current) inputRef.current.value = ''
      },
    })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Archive className="h-5 w-5" />
          {t('sourcesBatch.takeoutTitle')}
        </CardTitle>
        <CardDescription>{t('sourcesBatch.takeoutDesc')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-4">
        <div className="space-y-1">
          <Label htmlFor="takeout-file">{t('sourcesBatch.takeoutFile')}</Label>
          <Input
            id="takeout-file"
            ref={inputRef}
            type="file"
            accept=".zip,application/zip"
            onChange={(event) => setFile(event.target.files?.[0] ?? null)}
          />
        </div>
        <div className="flex justify-end">
          <Button onClick={start} disabled={!file || importTakeout.isPending}>
            {importTakeout.isPending ? (
              <Loader2 className="mr-2 h-4 w-4 animate-spin" />
            ) : (
              <Upload className="mr-2 h-4 w-4" />
            )}
            {importTakeout.isPending ? t('sourcesBatch.takeoutImporting') : t('sourcesBatch.takeoutImport')}
          </Button>
        </div>

        {result && (
          <div className="space-y-2 rounded-md border border-border p-3 text-sm" data-testid="takeout-result">
            <p className="font-medium">
              {t('sourcesBatch.takeoutSummary', {
                notebooks: result.notebooks.length,
                sources: result.sources,
                notes: result.notes,
              })}
            </p>
            {result.notebooks.length > 0 && (
              <ul className="list-disc space-y-1 pl-5">
                {result.notebooks.map((notebook) => (
                  <li key={notebook.id}>
                    <Link
                      href={`/notebooks/${encodeURIComponent(notebook.id)}`}
                      className="text-primary hover:underline"
                    >
                      {notebook.name}
                    </Link>
                  </li>
                ))}
              </ul>
            )}
            {result.skipped.length > 0 && (
              <div>
                <p className="text-muted-foreground">
                  {t('sourcesBatch.takeoutSkipped', { count: result.skipped.length })}
                </p>
                <ul className="max-h-32 list-disc space-y-0.5 overflow-y-auto pl-5 text-xs text-muted-foreground">
                  {result.skipped.map((item, index) => (
                    <li key={`${index}-${item}`}>{item}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}
      </CardContent>
    </Card>
  )
}
