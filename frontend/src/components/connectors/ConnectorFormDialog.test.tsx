import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { ConnectorFormDialog } from './ConnectorFormDialog'
import type { Connector, ConnectorType } from '@/lib/api/sources-batch'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const state = vi.hoisted(() => ({ save: vi.fn() }))

vi.mock('@/lib/hooks/use-sources-batch', () => ({
  useSaveConnector: () => ({ mutate: state.save, isPending: false }),
}))

const paperless: ConnectorType = {
  type: 'paperless',
  label: 'Paperless-ngx',
  auth: 'token',
  docs_anchor: 'paperless-ngx',
  config_fields: [
    {
      name: 'base_url',
      label: 'Server address',
      kind: 'url',
      required: true,
      help: 'Where Paperless-ngx runs',
      options: [],
      default: null,
    },
    { name: 'tags', label: 'Tags', kind: 'list', required: false, help: null, options: [], default: null },
    { name: 'inbox_only', label: 'Inbox only', kind: 'bool', required: false, help: null, options: [], default: false },
  ],
  secret_fields: [
    { name: 'token', label: 'API token', kind: 'password', required: true, help: null, options: [], default: null },
  ],
  selection_fields: [],
}

const stored: Connector = {
  id: 'connector:c1',
  type: 'paperless',
  name: 'Office scans',
  config: { base_url: 'https://paperless.example.test', tags: ['tax'], inbox_only: true },
  secrets_set: { token: true },
  status: 'ok',
  account: null,
  last_sync_at: null,
  last_error: null,
  created: null,
}

describe('ConnectorFormDialog', () => {
  beforeEach(() => vi.clearAllMocks())

  it('draws the form from the type field specs', () => {
    render(<ConnectorFormDialog open onOpenChange={vi.fn()} types={[paperless]} />)
    expect(screen.getByLabelText(/Server address/)).toHaveAttribute('type', 'url')
    expect(screen.getByText('Where Paperless-ngx runs')).toBeInTheDocument()
    expect(screen.getByLabelText('Tags').tagName).toBe('TEXTAREA')
    expect(screen.getByRole('checkbox', { name: 'Inbox only' })).toBeInTheDocument()
    expect(screen.getByLabelText(/API token/)).toHaveAttribute('type', 'password')
    expect(screen.getByRole('link', { name: /sourcesBatch.setupGuide/ })).toHaveAttribute(
      'href',
      expect.stringContaining('#paperless-ngx')
    )
  })

  it('blocks a new connector until the required secret is typed', () => {
    render(<ConnectorFormDialog open onOpenChange={vi.fn()} types={[paperless]} />)
    fireEvent.change(screen.getByLabelText(/Server address/), {
      target: { value: 'https://paperless.example.test' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    expect(state.save).not.toHaveBeenCalled()
    expect(screen.getByRole('alert')).toHaveTextContent('sourcesBatch.fillRequired')

    fireEvent.change(screen.getByLabelText(/API token/), { target: { value: 'test-token' } })
    fireEvent.change(screen.getByLabelText('Tags'), { target: { value: 'tax\nbills' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    expect(state.save).toHaveBeenCalledWith(
      {
        payload: {
          type: 'paperless',
          name: '',
          config: { base_url: 'https://paperless.example.test', tags: ['tax', 'bills'], inbox_only: false },
          secrets: { token: 'test-token' },
        },
      },
      expect.anything()
    )
  })

  it('keeps a stored secret when its field is left blank', () => {
    render(<ConnectorFormDialog open onOpenChange={vi.fn()} types={[paperless]} connector={stored} />)
    // Editing: no type picker, saved values filled in, secret never shown.
    expect(screen.queryByText('sourcesBatch.connectorType')).not.toBeInTheDocument()
    expect(screen.getByLabelText(/Server address/)).toHaveValue('https://paperless.example.test')
    expect(screen.getByLabelText(/API token/)).toHaveValue('')
    expect(screen.getByText('sourcesBatch.secretKeepHint')).toBeInTheDocument()

    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    expect(state.save).toHaveBeenCalledWith(
      {
        id: 'connector:c1',
        payload: {
          name: 'Office scans',
          config: { base_url: 'https://paperless.example.test', tags: ['tax'], inbox_only: true },
          secrets: null,
        },
      },
      expect.anything()
    )
  })

  it('sends a secret typed while editing', () => {
    render(<ConnectorFormDialog open onOpenChange={vi.fn()} types={[paperless]} connector={stored} />)
    fireEvent.change(screen.getByLabelText(/API token/), { target: { value: 'new-test-token' } })
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))
    expect(state.save.mock.calls[0][0].payload.secrets).toEqual({ token: 'new-test-token' })
  })
})
