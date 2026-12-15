'use client'

import { AppShell } from '@/components/layout/AppShell'
import { PrivacyDashboard } from '@/components/usage/PrivacyDashboard'

export default function PrivacyPage() {
  return (
    <AppShell>
      <div className="flex-1 overflow-y-auto">
        <div className="p-4 sm:p-6">
          <div className="max-w-5xl mx-auto space-y-6">
            <PrivacyDashboard />
          </div>
        </div>
      </div>
    </AppShell>
  )
}
