import { Suspense } from 'react'
import type { Metadata } from 'next'
import { OidcCallback } from '@/components/auth/OidcCallback'
import { ErrorBoundary } from '@/components/common/ErrorBoundary'

export const metadata: Metadata = { robots: { index: false, follow: false } }

export default function OidcCallbackPage() {
  return (
    <ErrorBoundary>
      <Suspense>
        <OidcCallback />
      </Suspense>
    </ErrorBoundary>
  )
}
