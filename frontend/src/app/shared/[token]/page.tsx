import type { Metadata } from 'next'
import { SharedPage } from '@/components/accounts/SharedPage'
import { ErrorBoundary } from '@/components/common/ErrorBoundary'

// A share link is not for search engines, and its token must not leak through
// the Referer of links followed from the page.
export const metadata: Metadata = {
  robots: { index: false, follow: false, nocache: true },
  referrer: 'no-referrer',
}

export default async function SharedLinkPage({ params }: { params: Promise<{ token: string }> }) {
  const { token } = await params
  return (
    <ErrorBoundary>
      <SharedPage token={token} />
    </ErrorBoundary>
  )
}
