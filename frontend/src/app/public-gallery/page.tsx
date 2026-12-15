import type { Metadata } from 'next'
import { PublicGalleryPage } from '@/components/gallery/PublicGalleryPage'
import { ErrorBoundary } from '@/components/common/ErrorBoundary'

// The public gallery (ADR-044) lives outside the dashboard: it needs no login.
// Its entries carry share-link tokens, so keep them out of search engines and
// out of the Referer of links followed from the page.
export const metadata: Metadata = {
  robots: { index: false, follow: false, nocache: true },
  referrer: 'no-referrer',
}

export default function PublicGalleryRoute() {
  return (
    <ErrorBoundary>
      <PublicGalleryPage />
    </ErrorBoundary>
  )
}
