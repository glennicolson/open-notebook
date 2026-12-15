'use client'

import { useState } from 'react'
import { Download, Loader2 } from 'lucide-react'

import { Badge } from '@/components/ui/badge'
import { Button } from '@/components/ui/button'
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from '@/components/ui/card'
import { Checkbox } from '@/components/ui/checkbox'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { BUNDLE_KINDS, bundleFilename } from '@/lib/api/bundles'
import { useBundleCatalog, useExportBundle } from '@/lib/hooks/use-bundles'
import { useToast } from '@/lib/hooks/use-toast'
import { useTranslation } from '@/lib/hooks/use-translation'
import { saveBlob } from '@/lib/utils/download'

import { kindLabel } from './library-labels'

type Selection = Record<string, string[]>

/** Kinds the server reports, known ones first in import order. */
export function orderedKinds(catalog: Record<string, unknown>): string[] {
  const known = BUNDLE_KINDS.filter((kind) => kind in catalog) as string[]
  return [...known, ...Object.keys(catalog).filter((kind) => !known.includes(kind))]
}

export function LibraryExportCard() {
  const { t } = useTranslation()
  const { toast } = useToast()
  const { data: catalog, isLoading } = useBundleCatalog()
  const exportBundle = useExportBundle()
  const [selection, setSelection] = useState<Selection>({})
  const [name, setName] = useState('')
  const [description, setDescription] = useState('')

  const kinds = catalog ? orderedKinds(catalog) : []
  const selectedCount = Object.values(selection).reduce((sum, ids) => sum + ids.length, 0)

  const toggle = (kind: string, id: string, checked: boolean) =>
    setSelection((current) => {
      const ids = current[kind] ?? []
      return {
        ...current,
        [kind]: checked ? Array.from(new Set([...ids, id])) : ids.filter((item) => item !== id),
      }
    })

  const setAll = (kind: string, checked: boolean) =>
    setSelection((current) => ({
      ...current,
      [kind]: checked ? (catalog?.[kind] ?? []).map((item) => item.id) : [],
    }))

  const handleExport = () => {
    // Only kinds with a pick: a kind left out of `selection` is not exported.
    const picked = Object.fromEntries(Object.entries(selection).filter(([, ids]) => ids.length > 0))
    exportBundle.mutate(
      { name: name.trim(), description: description.trim(), selection: picked },
      {
        onSuccess: (bundle) => {
          const blob = new Blob([JSON.stringify(bundle, null, 2)], { type: 'application/json' })
          saveBlob(blob, bundleFilename(name || String(bundle.name ?? '')))
          toast({ title: t('common.success'), description: t('clients.library.exportDone') })
        },
      }
    )
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle className="flex items-center gap-2">
          <Download className="h-5 w-5" />
          {t('clients.library.exportTitle')}
        </CardTitle>
        <CardDescription>{t('clients.library.exportDesc')}</CardDescription>
      </CardHeader>
      <CardContent className="space-y-5">
        {isLoading ? (
          <div className="flex items-center gap-2 text-sm text-muted-foreground">
            <Loader2 className="h-4 w-4 animate-spin" />
            {t('common.loading')}
          </div>
        ) : (
          <div className="grid gap-4 md:grid-cols-2">
            {kinds.map((kind) => {
              const items = catalog?.[kind] ?? []
              const picked = selection[kind] ?? []
              const allPicked = items.length > 0 && picked.length === items.length
              return (
                <fieldset key={kind} className="space-y-2 rounded-md border p-3">
                  <div className="flex items-center justify-between gap-2">
                    <legend className="text-sm font-medium">{kindLabel(t, kind)}</legend>
                    {items.length > 0 ? (
                      <Button
                        type="button"
                        variant="ghost"
                        size="sm"
                        onClick={() => setAll(kind, !allPicked)}
                      >
                        {allPicked ? t('clients.library.selectNone') : t('clients.library.selectAll')}
                      </Button>
                    ) : null}
                  </div>
                  {items.length === 0 ? (
                    <p className="text-xs text-muted-foreground">{t('clients.library.emptyKind')}</p>
                  ) : (
                    <div className="max-h-56 space-y-1.5 overflow-y-auto pr-1">
                      {items.map((item) => {
                        const id = `export-${kind}-${item.id}`
                        return (
                          <div key={item.id} className="flex items-center gap-2">
                            <Checkbox
                              id={id}
                              checked={picked.includes(item.id)}
                              onCheckedChange={(checked) => toggle(kind, item.id, checked === true)}
                            />
                            <Label htmlFor={id} className="font-normal">
                              {item.title || item.name}
                            </Label>
                            {item.builtin ? (
                              <Badge variant="secondary">{t('clients.library.builtin')}</Badge>
                            ) : null}
                          </div>
                        )
                      })}
                    </div>
                  )}
                </fieldset>
              )
            })}
          </div>
        )}

        <div className="grid gap-4 md:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="bundle-name">{t('clients.library.nameLabel')}</Label>
            <Input
              id="bundle-name"
              value={name}
              maxLength={120}
              placeholder={t('clients.library.namePlaceholder')}
              onChange={(event) => setName(event.target.value)}
            />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="bundle-description">{t('clients.library.descriptionLabel')}</Label>
            <Textarea
              id="bundle-description"
              rows={2}
              maxLength={2000}
              value={description}
              onChange={(event) => setDescription(event.target.value)}
            />
          </div>
        </div>

        <div className="flex items-center justify-end gap-3">
          <span className="text-sm text-muted-foreground">
            {t('clients.library.selectedCount', { count: selectedCount })}
          </span>
          <Button onClick={handleExport} disabled={selectedCount === 0 || exportBundle.isPending}>
            {exportBundle.isPending ? (
              <Loader2 className="h-4 w-4 mr-2 animate-spin" />
            ) : (
              <Download className="h-4 w-4 mr-2" />
            )}
            {t('clients.library.export')}
          </Button>
        </div>
      </CardContent>
    </Card>
  )
}
