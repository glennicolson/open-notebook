'use client'

import { ChangeEvent, useState } from 'react'
import { Loader2, Upload } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import {
  type Bundle,
  type BundleImportResult,
  type BundlePreviewItem,
  type ConflictMode,
  bundleItemKey,
  parseBundle,
} from '@/lib/api/bundles'
import { useImportBundle, usePreviewBundle } from '@/lib/hooks/use-bundles'
import { useTranslation } from '@/lib/hooks/use-translation'

import { ACTION_LABEL_KEYS, kindLabel, STATUS_LABEL_KEYS } from './library-labels'

const ACTION_VARIANT: Record<BundlePreviewItem['action'], 'default' | 'secondary' | 'destructive'> = {
  create: 'default',
  conflict: 'secondary',
  invalid: 'destructive',
}

const STATUS_VARIANT: Record<
  BundleImportResult['status'],
  'default' | 'secondary' | 'destructive' | 'outline'
> = {
  created: 'default',
  replaced: 'default',
  renamed: 'default',
  skipped: 'outline',
  invalid: 'destructive',
}

export function LibraryImportCard() {
  const { t } = useTranslation()
  const preview = usePreviewBundle()
  const importBundle = useImportBundle()

  const [bundle, setBundle] = useState<Bundle | null>(null)
  const [fileError, setFileError] = useState<string | null>(null)
  const [items, setItems] = useState<BundlePreviewItem[] | null>(null)
  const [selected, setSelected] = useState<string[]>([])
  const [onConflict, setOnConflict] = useState<ConflictMode>('skip')
  const [results, setResults] = useState<BundleImportResult[] | null>(null)
  // Bumped to clear the file input after an import.
  const [inputKey, setInputKey] = useState(0)

  const importable = (items ?? []).filter((item) => item.action !== 'invalid')

  const reset = () => {
    setBundle(null)
    setItems(null)
    setSelected([])
    setResults(null)
    setFileError(null)
  }

  const handleFile = async (event: ChangeEvent<HTMLInputElement>) => {
    reset()
    const file = event.target.files?.[0]
    if (!file) return
    const parsed = parseBundle(await file.text())
    if (!parsed) {
      setFileError(t('clients.library.invalidFile'))
      return
    }
    setBundle(parsed)
    preview.mutate(parsed, {
      onSuccess: (plan) => {
        setItems(plan)
        setSelected(plan.filter((item) => item.action !== 'invalid').map(bundleItemKey))
      },
    })
  }

  const toggle = (key: string, checked: boolean) =>
    setSelected((current) =>
      checked ? Array.from(new Set([...current, key])) : current.filter((item) => item !== key)
    )

  const handleImport = () => {
    if (!bundle) return
    importBundle.mutate(
      { bundle, onConflict, selected },
      {
        onSuccess: (data) => {
          setResults(data)
          setItems(null)
          setBundle(null)
          setSelected([])
          setInputKey((key) => key + 1)
        },
      }
    )
  }

  const bundleName = typeof bundle?.name === 'string' ? bundle.name : ''
  const bundleDescription = typeof bundle?.description === 'string' ? bundle.description : ''
  const hasConflicts = (items ?? []).some((item) => item.action === 'conflict')

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Upload className="h-5 w-5" />
          {t('clients.library.importTitle')}
        </CardTitle>
        <CardDescription>{t('clients.library.importDesc')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        <div className="space-y-1.5">
          <Label htmlFor="bundle-file">{t('clients.library.fileLabel')}</Label>
          <Input
            key={inputKey}
            id="bundle-file"
            type="file"
            accept="application/json,.json"
            onChange={handleFile}
          />
          {fileError ? <p className="text-sm text-destructive">{fileError}</p> : null}
        </div>

        {preview.isPending ? (
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" />
            {t('common.loading')}
          </div>
        ) : null}

        {items ? (
          <div className="space-y-4">
            {bundleName ? (
              <div>
                <p className="font-medium">{bundleName}</p>
                {bundleDescription ? (
                  <p className="text-sm text-muted-foreground">{bundleDescription}</p>
                ) : null}
              </div>
            ) : null}

            {items.length === 0 ? (
              <p className="text-sm text-muted-foreground">{t('clients.library.noItems')}</p>
            ) : (
              <div className="overflow-x-auto rounded-md border">
                <table className="w-full text-sm">
                  <thead className="bg-muted/50 text-left">
                    <tr>
                      <th className="w-10 p-2">
                        <span className="sr-only">{t('clients.library.colSelect')}</span>
                      </th>
                      <th className="p-2 font-medium">{t('clients.library.colKind')}</th>
                      <th className="p-2 font-medium">{t('clients.library.colName')}</th>
                      <th className="p-2 font-medium">{t('clients.library.colAction')}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y">
                    {items.map((item, index) => {
                      const key = bundleItemKey(item)
                      const id = `import-item-${index}`
                      return (
                        <tr key={`${key}-${index}`}>
                          <td className="p-2">
                            <Checkbox
                              id={id}
                              aria-label={item.title || item.name}
                              disabled={item.action === 'invalid'}
                              checked={item.action !== 'invalid' && selected.includes(key)}
                              onCheckedChange={(checked) => toggle(key, checked === true)}
                            />
                          </td>
                          <td className="p-2 text-muted-foreground">{kindLabel(t, item.kind)}</td>
                          <td className="p-2">
                            <label htmlFor={id}>{item.title || item.name}</label>
                            {item.error ? (
                              <p className="text-xs text-destructive">{item.error}</p>
                            ) : null}
                          </td>
                          <td className="p-2">
                            <Badge variant={ACTION_VARIANT[item.action]}>
                              {t(ACTION_LABEL_KEYS[item.action])}
                            </Badge>
                          </td>
                        </tr>
                      )
                    })}
                  </tbody>
                </table>
              </div>
            )}

            {importable.length > 0 ? (
              <div className="flex flex-wrap items-end justify-between gap-4">
                <div className="space-y-1.5">
                  <Label htmlFor="bundle-conflict">{t('clients.library.conflictLabel')}</Label>
                  <Select
                    value={onConflict}
                    onValueChange={(value) => setOnConflict(value as ConflictMode)}
                  >
                    <SelectTrigger id="bundle-conflict" className="w-64" disabled={!hasConflicts}>
                      <SelectValue />
                    </SelectTrigger>
                    <SelectContent>
                      <SelectItem value="skip">{t('clients.library.conflict.skip')}</SelectItem>
                      <SelectItem value="replace">{t('clients.library.conflict.replace')}</SelectItem>
                      <SelectItem value="rename">{t('clients.library.conflict.rename')}</SelectItem>
                    </SelectContent>
                  </Select>
                </div>
                <div className="flex items-center gap-3">
                  <Button variant="outline" onClick={() => { reset(); setInputKey((key) => key + 1) }}>
                    {t('common.cancel')}
                  </Button>
                  <Button onClick={handleImport} disabled={selected.length === 0 || importBundle.isPending}>
                    {importBundle.isPending ? <Loader2 className="h-4 w-4 mr-2 animate-spin" /> : null}
                    {t('clients.library.importButton', { count: selected.length })}
                  </Button>
                </div>
              </div>
            ) : null}
          </div>
        ) : null}

        {results ? (
          <div className="space-y-2">
            <p className="text-sm font-medium">{t('clients.library.resultsTitle')}</p>
            <ul className="divide-y rounded-md border text-sm">
              {results.map((result, index) => (
                <li key={`${result.kind}:${result.name}-${index}`} className="flex flex-wrap items-center gap-2 p-2">
                  <span className="text-muted-foreground">{kindLabel(t, result.kind)}</span>
                  <span className="font-medium">{result.name}</span>
                  <Badge variant={STATUS_VARIANT[result.status]}>
                    {result.status === 'renamed' && result.new_name
                      ? t('clients.library.status.renamedTo', { name: result.new_name })
                      : t(STATUS_LABEL_KEYS[result.status])}
                  </Badge>
                  {result.error ? <span className="text-xs text-destructive">{result.error}</span> : null}
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </CardContent>
    </Card>
  )
}
