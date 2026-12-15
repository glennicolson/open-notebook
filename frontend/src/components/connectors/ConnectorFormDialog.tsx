'use client'

import { useMemo, useState } from 'react'
import { ExternalLink, Loader2 } from 'lucide-react'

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
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import type { Connector, ConnectorType } from '@/lib/api/sources-batch'
import { useSaveConnector } from '@/lib/hooks/use-sources-batch'
import { useTranslation } from '@/lib/hooks/use-translation'
import {
  FieldValues,
  connectorDocsUrl,
  fieldValuesToPayload,
  initialFieldValue,
  missingSecrets,
  secretsToPayload,
} from '@/lib/utils/sources-batch'
import { ConnectorFieldInput } from './ConnectorFieldInput'

interface ConnectorFormDialogProps {
  open: boolean
  onOpenChange: (open: boolean) => void
  types: ConnectorType[]
  /** The connector to edit; absent to add one. */
  connector?: Connector | null
}

function initialValues(type: ConnectorType | undefined, stored?: Record<string, unknown>): FieldValues {
  const values: FieldValues = {}
  for (const spec of type?.config_fields ?? []) {
    values[spec.name] = initialFieldValue(spec, stored?.[spec.name])
  }
  return values
}

/**
 * Add or edit a connector. The form is drawn from the type's field specs.
 * Secrets are write-only: the API only says whether each one is set, and a
 * blank secret field keeps the stored value. Mount it with a `key` so a new
 * open starts from a clean form.
 */
export function ConnectorFormDialog({ open, onOpenChange, types, connector }: ConnectorFormDialogProps) {
  const { t } = useTranslation()
  const save = useSaveConnector()
  const editing = !!connector
  const [typeName, setTypeName] = useState<string>(connector?.type ?? types[0]?.type ?? '')
  const type = useMemo(() => types.find((item) => item.type === typeName), [types, typeName])
  const [name, setName] = useState(connector?.name ?? '')
  const [values, setValues] = useState<FieldValues>(() => initialValues(type, connector?.config))
  const [secrets, setSecrets] = useState<Record<string, string>>({})
  const [submitted, setSubmitted] = useState(false)

  const stored = connector?.secrets_set ?? {}
  const missing = type ? missingSecrets(type.secret_fields, secrets, stored) : []
  const missingConfig = (type?.config_fields ?? []).filter((spec) => {
    const value = values[spec.name]
    return spec.required && spec.kind !== 'bool' && (value === '' || value === undefined || value === null)
  })
  const invalid = !type || missing.length > 0 || missingConfig.length > 0

  const changeType = (next: string) => {
    setTypeName(next)
    setValues(initialValues(types.find((item) => item.type === next)))
    setSecrets({})
  }

  const submit = () => {
    setSubmitted(true)
    if (invalid || !type) return
    const config = fieldValuesToPayload(type.config_fields, values)
    const secretPayload = secretsToPayload(type.secret_fields, secrets)
    const onSuccess = () => onOpenChange(false)
    if (connector) {
      save.mutate(
        {
          id: connector.id,
          payload: {
            name: name.trim() || connector.name,
            config,
            secrets: Object.keys(secretPayload).length > 0 ? secretPayload : null,
          },
        },
        { onSuccess }
      )
    } else {
      save.mutate(
        { payload: { type: type.type, name: name.trim(), config, secrets: secretPayload } },
        { onSuccess }
      )
    }
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-w-lg max-h-[90vh] overflow-y-auto">
        <DialogHeader>
          <DialogTitle>
            {editing ? t('sourcesBatch.editConnector') : t('sourcesBatch.addConnector')}
          </DialogTitle>
          <DialogDescription>{t('sourcesBatch.connectorFormDesc')}</DialogDescription>
        </DialogHeader>

        <div className="space-y-4">
          {!editing && (
            <div className="space-y-1">
              <Label htmlFor="connector-type">{t('sourcesBatch.connectorType')}</Label>
              <Select value={typeName} onValueChange={changeType}>
                <SelectTrigger id="connector-type">
                  <SelectValue placeholder={t('sourcesBatch.chooseConnectorType')} />
                </SelectTrigger>
                <SelectContent>
                  {types.map((item) => (
                    <SelectItem key={item.type} value={item.type}>
                      {item.label}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
          )}

          {type && (
            <a
              href={connectorDocsUrl(type.docs_anchor)}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center gap-1 text-xs text-primary hover:underline"
            >
              {t('sourcesBatch.setupGuide', { name: type.label })}
              <ExternalLink className="h-3 w-3" />
            </a>
          )}

          <div className="space-y-1">
            <Label htmlFor="connector-name">{t('sourcesBatch.connectorName')}</Label>
            <Input
              id="connector-name"
              value={name}
              placeholder={type?.label}
              onChange={(event) => setName(event.target.value)}
            />
          </div>

          {type?.config_fields.map((spec) => (
            <ConnectorFieldInput
              key={spec.name}
              spec={spec}
              idPrefix="connector-config"
              value={values[spec.name]}
              onChange={(value) => setValues((current) => ({ ...current, [spec.name]: value }))}
            />
          ))}

          {type && type.secret_fields.length > 0 && (
            <fieldset className="space-y-3 rounded-md border border-border p-3">
              <legend className="px-1 text-sm font-medium">{t('sourcesBatch.secrets')}</legend>
              {type.secret_fields.map((spec) => (
                <ConnectorFieldInput
                  key={spec.name}
                  spec={{ ...spec, kind: 'password' }}
                  idPrefix="connector-secret"
                  value={secrets[spec.name] ?? ''}
                  placeholder={stored[spec.name] ? t('sourcesBatch.secretStoredPlaceholder') : ''}
                  storedHint={stored[spec.name] ? t('sourcesBatch.secretKeepHint') : undefined}
                  onChange={(value) =>
                    setSecrets((current) => ({ ...current, [spec.name]: String(value ?? '') }))
                  }
                />
              ))}
            </fieldset>
          )}

          {submitted && invalid && (
            <p className="text-sm text-destructive" role="alert">
              {t('sourcesBatch.fillRequired')}
            </p>
          )}
        </div>

        <DialogFooter>
          <Button type="button" variant="outline" onClick={() => onOpenChange(false)}>
            {t('common.cancel')}
          </Button>
          <Button type="button" onClick={submit} disabled={save.isPending || !type}>
            {save.isPending ? <Loader2 className="mr-2 h-4 w-4 animate-spin" /> : null}
            {t('common.save')}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
