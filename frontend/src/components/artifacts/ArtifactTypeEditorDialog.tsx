'use client'

import { useState } from 'react'

import { ARTIFACT_FORMAT_KEYS, ARTIFACT_RENDERER_KEYS } from '@/components/artifacts/artifact-labels'
import { ModelSelector } from '@/components/common/ModelSelector'
import { Button } from '@/components/ui/button'
import { Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle } from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from '@/components/ui/select'
import { Textarea } from '@/components/ui/textarea'
import { useArtifactFormats, useSaveArtifactType } from '@/lib/hooks/use-artifacts'
import { useTranslation } from '@/lib/hooks/use-translation'
import type { ArtifactOutputFormat, ArtifactType } from '@/lib/types/artifacts'

const NAME_PATTERN = /^[a-z][a-z0-9_]{1,39}$/

// What the server offers when the formats request has not answered yet.
const FALLBACK_RENDERERS: Record<ArtifactOutputFormat, string[]> = {
  markdown: ['markdown'],
  mermaid: ['mermaid'],
  json: ['json'],
  html: ['site'],
}

interface ArtifactTypeEditorDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  /** The type to edit; a new type when absent. */
  artifactType?: ArtifactType
}

interface FormState {
  name: string
  title: string
  description: string
  prompt: string
  output_format: ArtifactOutputFormat
  renderer: string
  schema: string
  model_id: string
}

const initialState = (artifactType?: ArtifactType): FormState => ({
  name: artifactType?.name ?? '',
  title: artifactType?.title ?? '',
  description: artifactType?.description ?? '',
  prompt: artifactType?.prompt ?? '',
  output_format: artifactType?.output_format ?? 'markdown',
  renderer: artifactType?.renderer ?? 'markdown',
  schema: artifactType?.json_schema ? JSON.stringify(artifactType.json_schema, null, 2) : '',
  model_id: artifactType?.model_id ?? '',
})

/** Parses the schema field: `null` when empty, `undefined` when it is not a JSON object. */
export function parseSchemaText(text: string): Record<string, unknown> | null | undefined {
  if (!text.trim()) return null
  try {
    const parsed: unknown = JSON.parse(text)
    return parsed && typeof parsed === 'object' && !Array.isArray(parsed)
      ? (parsed as Record<string, unknown>)
      : undefined
  } catch {
    return undefined
  }
}

export function ArtifactTypeEditorDialog({ open, onOpenChange, artifactType }: ArtifactTypeEditorDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90vh] max-w-3xl flex-col">
        {/* Keyed so each opening starts from the type's stored values. */}
        {open && <EditorForm key={artifactType?.id ?? 'new'} artifactType={artifactType} onDone={() => onOpenChange(false)} />}
      </DialogContent>
    </Dialog>
  )
}

function EditorForm({ artifactType, onDone }: { artifactType?: ArtifactType; onDone: () => void }) {
  const { t } = useTranslation()
  const { data: formats } = useArtifactFormats()
  const save = useSaveArtifactType()
  const [form, setForm] = useState<FormState>(() => initialState(artifactType))
  const [submitted, setSubmitted] = useState(false)
  const isEditing = !!artifactType

  const renderers = formats?.renderers[form.output_format] ?? FALLBACK_RENDERERS[form.output_format]
  const schema = form.output_format === 'json' ? parseSchemaText(form.schema) : null
  const errors = {
    name: !isEditing && !NAME_PATTERN.test(form.name),
    title: !form.title.trim(),
    prompt: !form.prompt.trim(),
    schema: schema === undefined,
  }
  const invalid = Object.values(errors).some(Boolean)
  const set = <Key extends keyof FormState>(key: Key, value: FormState[Key]) =>
    setForm(previous => ({ ...previous, [key]: value }))

  const changeFormat = (value: ArtifactOutputFormat) => {
    const options = formats?.renderers[value] ?? FALLBACK_RENDERERS[value]
    setForm(previous => ({
      ...previous,
      output_format: value,
      renderer: options.includes(previous.renderer) ? previous.renderer : options[0],
    }))
  }

  const submit = (event: React.FormEvent) => {
    event.preventDefault()
    setSubmitted(true)
    if (invalid) return
    save.mutate(
      {
        id: artifactType?.id,
        data: {
          name: form.name,
          title: form.title.trim(),
          description: form.description.trim(),
          prompt: form.prompt,
          output_format: form.output_format,
          renderer: form.renderer,
          json_schema: schema ?? null,
          model_id: form.model_id || null,
        },
      },
      { onSuccess: onDone }
    )
  }

  return (
    <form onSubmit={submit} className="flex min-h-0 flex-1 flex-col gap-4" noValidate>
      <DialogHeader>
        <DialogTitle>{isEditing ? t('artifacts.editType') : t('artifacts.newType')}</DialogTitle>
        <DialogDescription>{t('artifacts.typeEditorDesc')}</DialogDescription>
      </DialogHeader>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto pr-1">
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="artifact-type-name">{t('artifacts.typeName')}</Label>
            <Input
              id="artifact-type-name"
              value={form.name}
              disabled={isEditing}
              onChange={event => set('name', event.target.value)}
              aria-invalid={submitted && errors.name}
              aria-describedby="artifact-type-name-hint"
              autoComplete="off"
            />
            <p
              id="artifact-type-name-hint"
              className={submitted && errors.name ? 'text-xs text-destructive' : 'text-xs text-muted-foreground'}
            >
              {t('artifacts.typeNameHint')}
            </p>
          </div>
          <div className="space-y-2">
            <Label htmlFor="artifact-type-title">{t('artifacts.typeTitle')}</Label>
            <Input
              id="artifact-type-title"
              value={form.title}
              maxLength={80}
              onChange={event => set('title', event.target.value)}
              aria-invalid={submitted && errors.title}
            />
          </div>
        </div>

        <div className="space-y-2">
          <Label htmlFor="artifact-type-description">{t('artifacts.typeDescription')}</Label>
          <Input
            id="artifact-type-description"
            value={form.description}
            maxLength={400}
            onChange={event => set('description', event.target.value)}
          />
        </div>

        <div className="space-y-2">
          <Label htmlFor="artifact-type-prompt">{t('artifacts.typePrompt')}</Label>
          <Textarea
            id="artifact-type-prompt"
            rows={8}
            className="font-mono text-sm"
            value={form.prompt}
            onChange={event => set('prompt', event.target.value)}
            aria-invalid={submitted && errors.prompt}
            aria-describedby="artifact-type-prompt-hint"
          />
          <p id="artifact-type-prompt-hint" className="text-xs text-muted-foreground">
            {t('artifacts.typePromptHint')}
          </p>
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-2">
            <Label htmlFor="artifact-type-format">{t('artifacts.typeFormat')}</Label>
            <Select value={form.output_format} onValueChange={value => changeFormat(value as ArtifactOutputFormat)}>
              <SelectTrigger id="artifact-type-format">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {(formats?.output_formats ?? (['markdown', 'mermaid', 'json'] as const)).map(format => (
                  <SelectItem key={format} value={format}>
                    {t(ARTIFACT_FORMAT_KEYS[format])}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
          <div className="space-y-2">
            <Label htmlFor="artifact-type-renderer">{t('artifacts.typeRenderer')}</Label>
            <Select value={form.renderer} onValueChange={value => set('renderer', value)}>
              <SelectTrigger id="artifact-type-renderer">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {renderers.map(renderer => (
                  <SelectItem key={renderer} value={renderer}>
                    {ARTIFACT_RENDERER_KEYS[renderer] ? t(ARTIFACT_RENDERER_KEYS[renderer]) : renderer}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
          </div>
        </div>

        {form.output_format === 'json' && (
          <div className="space-y-2">
            <Label htmlFor="artifact-type-schema">{t('artifacts.typeSchema')}</Label>
            <Textarea
              id="artifact-type-schema"
              rows={8}
              className="font-mono text-xs"
              spellCheck={false}
              value={form.schema}
              onChange={event => set('schema', event.target.value)}
              aria-invalid={submitted && errors.schema}
              aria-describedby="artifact-type-schema-hint"
            />
            <p
              id="artifact-type-schema-hint"
              className={submitted && errors.schema ? 'text-xs text-destructive' : 'text-xs text-muted-foreground'}
            >
              {submitted && errors.schema ? t('artifacts.typeSchemaInvalid') : t('artifacts.typeSchemaHint')}
            </p>
          </div>
        )}

        <div className="max-w-sm">
          <ModelSelector
            label={t('artifacts.typeModel')}
            modelType="language"
            value={form.model_id}
            onChange={value => set('model_id', value)}
            placeholder={t('artifacts.typeModelDefault')}
          />
        </div>
      </div>

      <DialogFooter>
        <Button type="button" variant="outline" onClick={onDone}>
          {t('common.cancel')}
        </Button>
        <Button type="submit" disabled={save.isPending}>
          {t('common.save')}
        </Button>
      </DialogFooter>
    </form>
  )
}
