'use client'

import { SettingsPage } from '@/components/layout/SettingsPage'
import { BackupRestoreCard } from '../components/BackupRestoreCard'
import { useTranslation } from '@/lib/hooks/use-translation'

/** Settings > Backup & restore. */
export default function BackupPage() {
  const { t } = useTranslation()

  return (
    <SettingsPage title={t('backup.title')}>
      <div className="mt-6"><BackupRestoreCard /></div>
    </SettingsPage>
  )
}
