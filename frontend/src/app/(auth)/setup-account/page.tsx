import { Suspense } from 'react'
import type { Metadata } from 'next'
import { SetupAccountForm } from '@/components/auth/SetupAccountForm'
import { ErrorBoundary } from '@/components/common/ErrorBoundary'

// The link carries a one-time code: keep it out of search engines and Referers.
export const metadata: Metadata = {
  robots: { index: false, follow: false },
  referrer: 'no-referrer',
}

export default function SetupAccountPage() {
  return (
    <ErrorBoundary>
      <Suspense>
        <SetupAccountForm />
      </Suspense>
    </ErrorBoundary>
  )
}
