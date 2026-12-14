import { fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { beforeEach, describe, expect, it, vi } from 'vitest'
import { toast } from 'sonner'
import { BackupRestoreCard } from './BackupRestoreCard'
import { backupApi } from '@/lib/api/backup'
import { insightsApi } from '@/lib/api/insights'
import { BackupInfo, RestoreResult } from '@/lib/types/backup'
import { useAuthStore } from '@/lib/stores/auth-store'

vi.mock('@/lib/api/backup', () => ({
  backupApi: {
    list: vi.fn(),
    create: vi.fn(),
    download: vi.fn(),
    delete: vi.fn(),
    restore: vi.fn(),
  },
}))

vi.mock('@/lib/api/insights', () => ({
  insightsApi: { waitForCommand: vi.fn() },
}))

vi.mock('sonner', () => ({
  toast: { error: vi.fn(), success: vi.fn() },
}))

const backup: BackupInfo = {
  name: 'backup-20261201-101500.tar.gz',
  size: 2048,
  created_at: '2026-12-01T10:15:00Z',
  app_version: '1.9.0',
  schema_version: 14,
  counts: { notebooks: 2, sources: 5, notes: 3, chat_sessions: 1, credentials: 1, files: 4 },
  file_count: 4,
  label: 'before upgrade',
  valid: true,
  error: null,
}

const restoreResult: RestoreResult = {
  backup_name: backup.name,
  schema_version_before: 14,
  schema_version_after: 14,
  tables_restored: 12,
  records_restored: 240,
  files_restored: 4,
  safety_backup: 'pre-restore-20261213.tar.gz',
  credential_count: 1,
  credentials_readable: false,
  interrupted_jobs: 0,
  warnings: ['2 uploaded files were missing from the archive'],
}

let queryClient: QueryClient

function renderCard() {
  queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={queryClient}>
      <BackupRestoreCard />
    </QueryClientProvider>
  )
}

async function openRestoreDialog() {
  renderCard()
  fireEvent.click(await screen.findByRole('button', { name: 'backup.restore' }))
  return screen.findByRole('dialog')
}

describe('BackupRestoreCard', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    vi.mocked(backupApi.list).mockResolvedValue([backup])
  })

  it('lists backups and says how provider credentials are handled', async () => {
    renderCard()

    expect(await screen.findByText(backup.name)).toBeInTheDocument()
    expect(screen.getByText('before upgrade')).toBeInTheDocument()
    expect(screen.getByText(/2\.0 KB/)).toBeInTheDocument()
    expect(screen.getByText('backup.counts')).toBeInTheDocument()
    expect(screen.getByText('backup.credentialsNote')).toBeInTheDocument()
  })

  it('says so when there are no backups', async () => {
    vi.mocked(backupApi.list).mockResolvedValue([])
    renderCard()

    expect(await screen.findByText('backup.empty')).toBeInTheDocument()
  })

  it('cannot restore a backup that failed validation', async () => {
    vi.mocked(backupApi.list).mockResolvedValue([
      { ...backup, valid: false, error: 'checksum mismatch' },
    ])
    renderCard()

    expect(await screen.findByText('checksum mismatch')).toBeInTheDocument()
    expect(screen.getByText('backup.invalid')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'backup.restore' })).toBeDisabled()
  })

  // The archive is written by a background worker: the button stays busy until
  // the job finishes, and only then is the list read again.
  it('shows a running state until the backup job completes, then refreshes the list', async () => {
    vi.mocked(backupApi.create).mockResolvedValue({ job_id: 'command:1', status: 'submitted' })
    let finishJob!: (status: Awaited<ReturnType<typeof insightsApi.waitForCommand>>) => void
    vi.mocked(insightsApi.waitForCommand).mockReturnValue(
      new Promise((resolve) => {
        finishJob = resolve
      })
    )
    renderCard()
    await screen.findByText(backup.name)

    fireEvent.change(screen.getByLabelText('backup.labelField'), { target: { value: ' nightly ' } })
    fireEvent.click(screen.getByRole('button', { name: 'backup.create' }))

    const busy = await screen.findByRole('button', { name: 'common.creating' })
    expect(busy).toBeDisabled()
    expect(backupApi.create).toHaveBeenCalledWith('nightly')
    await waitFor(() => expect(insightsApi.waitForCommand).toHaveBeenCalledWith('command:1'))
    expect(backupApi.list).toHaveBeenCalledTimes(1)

    finishJob({ status: 'completed' } as Awaited<ReturnType<typeof insightsApi.waitForCommand>>)

    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('backup.createSuccess'))
    await waitFor(() => expect(backupApi.list).toHaveBeenCalledTimes(2))
    expect(screen.getByRole('button', { name: 'backup.create' })).toBeEnabled()
  })

  it('reports a backup job that failed', async () => {
    vi.mocked(backupApi.create).mockResolvedValue({ job_id: 'command:1', status: 'submitted' })
    vi.mocked(insightsApi.waitForCommand).mockResolvedValue({
      status: 'failed',
      error_message: 'No space left on device',
    } as Awaited<ReturnType<typeof insightsApi.waitForCommand>>)
    renderCard()
    await screen.findByText(backup.name)

    fireEvent.click(screen.getByRole('button', { name: 'backup.create' }))

    await waitFor(() => expect(toast.error).toHaveBeenCalledWith('No space left on device'))
    expect(toast.success).not.toHaveBeenCalled()
  })

  // Restoring replaces everything, so the destructive button stays disabled
  // until the acknowledgement is ticked, and `force` is only sent after it.
  it('restores only after the replacement is acknowledged, then shows the result', async () => {
    vi.mocked(backupApi.restore).mockResolvedValue(restoreResult)
    const dialog = await openRestoreDialog()

    expect(within(dialog).getByText('backup.restoreWarning')).toBeInTheDocument()
    expect(within(dialog).getByText('backup.restoreSafety')).toBeInTheDocument()
    expect(within(dialog).getByText('backup.credentialsNote')).toBeInTheDocument()

    const confirm = within(dialog).getByRole('button', { name: 'backup.restoreConfirm' })
    expect(confirm).toBeDisabled()
    fireEvent.click(confirm)
    expect(backupApi.restore).not.toHaveBeenCalled()

    fireEvent.click(within(dialog).getByRole('checkbox', { name: 'backup.restoreConfirmCheckbox' }))
    expect(confirm).toBeEnabled()
    fireEvent.click(confirm)

    await waitFor(() =>
      expect(backupApi.restore).toHaveBeenCalledWith({ kind: 'server', name: backup.name }, true, undefined)
    )

    const result = await screen.findByTestId('restore-result')
    expect(within(result).getByText('backup.resultRecords')).toBeInTheDocument()
    expect(within(result).getByText('backup.resultSafetyBackup')).toBeInTheDocument()
    expect(within(result).getByText('backup.resultCredentialsUnreadable')).toBeInTheDocument()
    expect(within(result).getByText('2 uploaded files were missing from the archive')).toBeInTheDocument()
  })

  it('asks for the current password while a login is set', async () => {
    vi.mocked(backupApi.restore).mockResolvedValue(restoreResult)
    useAuthStore.setState({ authRequired: true })
    try {
      const dialog = await openRestoreDialog()
      fireEvent.click(within(dialog).getByRole('checkbox', { name: 'backup.restoreConfirmCheckbox' }))
      const confirm = within(dialog).getByRole('button', { name: 'backup.restoreConfirm' })
      expect(confirm).toBeDisabled()

      fireEvent.change(within(dialog).getByLabelText('loginSettings.currentPassword'), {
        target: { value: 'the password' },
      })
      expect(confirm).toBeEnabled()
      fireEvent.click(confirm)

      await waitFor(() =>
        expect(backupApi.restore).toHaveBeenCalledWith(
          { kind: 'server', name: backup.name },
          true,
          'the password',
        )
      )
    } finally {
      useAuthStore.setState({ authRequired: null })
    }
  })

  it('refreshes every cached query after a restore', async () => {
    vi.mocked(backupApi.restore).mockResolvedValue(restoreResult)
    const dialog = await openRestoreDialog()
    const invalidate = vi.spyOn(queryClient, 'invalidateQueries')

    fireEvent.click(within(dialog).getByRole('checkbox'))
    fireEvent.click(within(dialog).getByRole('button', { name: 'backup.restoreConfirm' }))

    await screen.findByTestId('restore-result')
    // No filter: the whole cache, not just the backups list.
    expect(invalidate).toHaveBeenCalledWith()
  })

  it("shows the server's reason when a restore is refused", async () => {
    vi.mocked(backupApi.restore).mockRejectedValue({
      response: { status: 400, data: { detail: 'Backup was made by a newer version' } },
    })
    const dialog = await openRestoreDialog()

    fireEvent.click(within(dialog).getByRole('checkbox'))
    fireEvent.click(within(dialog).getByRole('button', { name: 'backup.restoreConfirm' }))

    expect(await within(dialog).findByRole('alert')).toHaveTextContent('Backup was made by a newer version')
    expect(screen.queryByTestId('restore-result')).not.toBeInTheDocument()
  })

  it('restores from an uploaded archive', async () => {
    vi.mocked(backupApi.restore).mockResolvedValue({ ...restoreResult, credentials_readable: true, warnings: [] })
    const { container } = renderCard()
    await screen.findByText(backup.name)

    const file = new File(['archive'], 'elsewhere.tar.gz', { type: 'application/gzip' })
    fireEvent.change(container.querySelector('input[type="file"]')!, { target: { files: [file] } })

    const dialog = await screen.findByRole('dialog')
    expect(backupApi.restore).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole('checkbox'))
    fireEvent.click(within(dialog).getByRole('button', { name: 'backup.restoreConfirm' }))

    await waitFor(() => expect(backupApi.restore).toHaveBeenCalledWith({ kind: 'file', file }, true, undefined))
  })

  it('deletes a backup after confirmation', async () => {
    vi.mocked(backupApi.delete).mockResolvedValue({ success: true, name: backup.name })
    renderCard()

    fireEvent.click(await screen.findByRole('button', { name: 'common.delete' }))
    expect(backupApi.delete).not.toHaveBeenCalled()

    const dialog = await screen.findByRole('alertdialog')
    fireEvent.click(within(dialog).getByRole('button', { name: 'common.delete' }))

    await waitFor(() => expect(backupApi.delete).toHaveBeenCalledWith(backup.name))
    await waitFor(() => expect(toast.success).toHaveBeenCalledWith('backup.deleteSuccess'))
  })
})
