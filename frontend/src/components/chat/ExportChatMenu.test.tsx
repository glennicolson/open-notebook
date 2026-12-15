import { beforeEach, describe, expect, it, vi } from 'vitest'
import { fireEvent, render, screen, waitFor } from '@testing-library/react'
import { toast } from 'sonner'

import { ExportChatMenu } from './ExportChatMenu'
import apiClient from '@/lib/api/client'
import { chatExportApi, readBlobErrorDetail } from '@/lib/api/chat-export'
import { saveBlob } from '@/lib/utils/download'

// useTranslation is mocked globally in setup.ts (t returns the key string)

vi.mock('@/lib/api/client', () => ({
  default: { get: vi.fn() },
}))

vi.mock('@/lib/utils/download', async importOriginal => ({
  ...(await importOriginal<typeof import('@/lib/utils/download')>()),
  saveBlob: vi.fn(),
}))

vi.mock('sonner', () => ({
  toast: { success: vi.fn(), error: vi.fn() },
}))

function openMenu() {
  const trigger = screen.getByRole('button', { name: 'chatFeatures.exportChat.label' })
  fireEvent.keyDown(trigger, { key: 'ArrowDown' })
  return trigger
}

describe('ExportChatMenu', () => {
  beforeEach(() => {
    vi.clearAllMocks()
  })

  it('is disabled without a session', () => {
    render(<ExportChatMenu sessionId={null} />)
    expect(screen.getByRole('button', { name: 'chatFeatures.exportChat.label' })).toBeDisabled()
  })

  it('is disabled when asked', () => {
    render(<ExportChatMenu sessionId="chat_session:1" disabled />)
    expect(screen.getByRole('button', { name: 'chatFeatures.exportChat.label' })).toBeDisabled()
  })

  it('offers the three formats and downloads the chosen one', async () => {
    const blob = new Blob(['%PDF-1.4'], { type: 'application/pdf' })
    vi.mocked(apiClient.get).mockResolvedValue({
      data: blob,
      headers: { 'content-disposition': 'attachment; filename="My chat.pdf"' },
    })

    render(<ExportChatMenu sessionId="chat_session:abc" />)
    openMenu()

    expect(await screen.findByText('chatFeatures.exportChat.markdown')).toBeInTheDocument()
    expect(screen.getByText('chatFeatures.exportChat.json')).toBeInTheDocument()
    fireEvent.click(screen.getByText('chatFeatures.exportChat.pdf'))

    await waitFor(() => expect(saveBlob).toHaveBeenCalledWith(blob, 'My chat.pdf'))
    expect(apiClient.get).toHaveBeenCalledWith('/chat/sessions/chat_session%3Aabc/export', {
      params: { format: 'pdf' },
      responseType: 'blob',
      timeout: 0,
    })
    expect(toast.success).toHaveBeenCalledWith('chatFeatures.exportChat.success')
  })

  it("shows the server's reason when the export fails", async () => {
    const body = new Blob([JSON.stringify({ detail: 'This chat has 3000 messages' })], {
      type: 'application/json',
    })
    vi.mocked(apiClient.get).mockRejectedValue({ response: { status: 400, data: body } })

    render(<ExportChatMenu sessionId="chat_session:abc" />)
    openMenu()
    fireEvent.click(await screen.findByText('chatFeatures.exportChat.markdown'))

    await waitFor(() =>
      expect(toast.error).toHaveBeenCalledWith('chatFeatures.exportChat.failed', {
        description: 'This chat has 3000 messages',
      })
    )
    expect(saveBlob).not.toHaveBeenCalled()
  })
})

describe('chat export api', () => {
  it('falls back to a generic name when the server gives none', async () => {
    const blob = new Blob(['{}'])
    vi.mocked(apiClient.get).mockResolvedValue({ data: blob, headers: {} })
    await chatExportApi.downloadSession('chat_session:x', 'json')
    expect(saveBlob).toHaveBeenCalledWith(blob, 'chat.json')
  })

  it('reads no detail from non-blob errors', async () => {
    expect(await readBlobErrorDetail(new Error('network'))).toBeNull()
    expect(await readBlobErrorDetail({ response: { data: new Blob(['not json']) } })).toBeNull()
  })
})
