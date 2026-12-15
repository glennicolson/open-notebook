import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen } from '@testing-library/react'

import { WidgetFormDialog } from './WidgetFormDialog'
import type { Widget, WidgetWithKey } from '@/lib/api/widgets'

// useTranslation is mocked globally in setup.ts (t returns the key string)

const state = vi.hoisted(() => ({ create: vi.fn(), update: vi.fn() }))

vi.mock('@/lib/hooks/use-widgets', () => ({
  useCreateWidget: () => ({ mutate: state.create, isPending: false }),
  useUpdateWidget: () => ({ mutate: state.update, isPending: false }),
}))

vi.mock('@/lib/hooks/use-notebooks', () => ({
  useNotebooks: () => ({ data: [{ id: 'notebook:n1', name: 'Physics' }] }),
}))

const widget: Widget = {
  id: 'widget:1',
  name: 'Docs helper',
  notebook_id: 'notebook:n1',
  notebook_name: 'Physics',
  key_hint: 'x9Qz',
  allowed_origins: ['https://www.example.com'],
  title: null,
  welcome_message: null,
  rate_limit_per_minute: 10,
  daily_limit: 500,
  usage_count: 0,
  used_today: 0,
  last_used: null,
  created: null,
}

const created: WidgetWithKey = {
  ...widget,
  key: 'onw_secret-widget-key',
  embed_snippet:
    '<script src="https://nb.example.com/widget.js" data-widget-key="onw_secret-widget-key" async></script>',
}

describe('WidgetFormDialog', () => {
  beforeEach(() => vi.clearAllMocks())

  it('needs a notebook before a widget can be created', () => {
    render(<WidgetFormDialog open onOpenChange={vi.fn()} />)

    fireEvent.change(screen.getByLabelText('clients.widgets.nameLabel'), {
      target: { value: 'Docs helper' },
    })
    fireEvent.change(screen.getByLabelText('clients.widgets.originsLabel'), {
      target: { value: 'https://www.example.com' },
    })
    expect(screen.getByRole('button', { name: 'clients.widgets.createSubmit' })).toBeDisabled()
    expect(state.create).not.toHaveBeenCalled()
  })

  it('shows the key and embed code once, with a warning, after create', () => {
    state.create.mockImplementation((_payload, options) => options.onSuccess(created))
    render(<WidgetFormDialog open onOpenChange={vi.fn()} widget={null} />)
    // Pick the notebook through the hidden native select Radix renders.
    const nativeSelect = document.querySelector('select') as HTMLSelectElement
    fireEvent.change(nativeSelect, { target: { value: 'notebook:n1' } })
    fireEvent.change(screen.getByLabelText('clients.widgets.nameLabel'), {
      target: { value: 'Docs helper' },
    })
    fireEvent.change(screen.getByLabelText('clients.widgets.originsLabel'), {
      target: { value: 'https://www.example.com\nhttps://docs.example.com' },
    })
    fireEvent.click(screen.getByRole('button', { name: 'clients.widgets.createSubmit' }))

    expect(state.create).toHaveBeenCalledWith(
      expect.objectContaining({
        name: 'Docs helper',
        notebook_id: 'notebook:n1',
        allowed_origins: ['https://www.example.com', 'https://docs.example.com'],
        rate_limit_per_minute: 10,
        daily_limit: 500,
      }),
      expect.anything()
    )
    expect(screen.getByText('clients.widgets.keyTitle')).toBeInTheDocument()
    expect(screen.getByText('clients.widgets.keyWarning')).toBeInTheDocument()
    expect(screen.getByLabelText('clients.widgets.keyLabel')).toHaveValue('onw_secret-widget-key')
    expect(screen.getByLabelText('clients.widgets.snippetLabel')).toHaveValue(created.embed_snippet)
  })

  it('edits without the notebook picker and without showing a key', () => {
    state.update.mockImplementation((_payload, options) => options.onSuccess(widget))
    const onOpenChange = vi.fn()
    render(<WidgetFormDialog open onOpenChange={onOpenChange} widget={widget} />)

    expect(screen.getByLabelText('clients.widgets.notebookLabel')).toHaveValue('Physics')
    fireEvent.click(screen.getByRole('button', { name: 'common.save' }))

    expect(state.update).toHaveBeenCalledWith(
      { id: 'widget:1', payload: expect.objectContaining({ allowed_origins: ['https://www.example.com'] }) },
      expect.anything()
    )
    expect(onOpenChange).toHaveBeenCalledWith(false)
    expect(screen.queryByText('clients.widgets.keyTitle')).not.toBeInTheDocument()
  })
})
