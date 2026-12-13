'use client'

import { useEffect, useState } from 'react'
import { AlertTriangle, ExternalLink, X } from 'lucide-react'
import { Alert, AlertDescription, AlertTitle } from '@/components/ui/alert'
import { useSystemHealth } from '@/lib/hooks/use-system-health'
import { useTranslation } from '@/lib/hooks/use-translation'

const TROUBLESHOOTING_URL =
  'https://github.com/lfnovo/open-notebook/blob/main/docs/6-TROUBLESHOOTING/processing-issues.md#sources-stay-queued-waiting-to-be-processed'

// Per browser session on purpose: a warning dismissed months ago must not
// hide a worker that stops today.
export const WORKER_WARNING_DISMISSED_KEY = 'open-notebook-worker-stalled-dismissed'

function readDismissed(): boolean {
  try {
    return window.sessionStorage.getItem(WORKER_WARNING_DISMISSED_KEY) === '1'
  } catch {
    return false
  }
}

/**
 * Warns when jobs are queued and no worker heartbeat was seen recently:
 * sources, embeddings and podcasts would otherwise wait with no explanation.
 * The API decides (`worker_stalled`). Dismissing hides it for this browser
 * session, or until the worker has recovered and stalls again.
 */
export function WorkerHealthBanner() {
  const { t } = useTranslation()
  const { data } = useSystemHealth()
  const stalled = data?.worker_stalled ?? false
  const [dismissed, setDismissed] = useState(readDismissed)

  // A recovery ends the dismissal, so the next stall is announced again.
  const [wasStalled, setWasStalled] = useState(stalled)
  if (wasStalled !== stalled) {
    setWasStalled(stalled)
    if (!stalled) setDismissed(false)
  }

  useEffect(() => {
    if (!data || stalled) return
    try {
      window.sessionStorage.removeItem(WORKER_WARNING_DISMISSED_KEY)
    } catch {
      // Storage can be unavailable (private mode); the banner still works.
    }
  }, [data, stalled])

  const dismiss = () => {
    setDismissed(true)
    try {
      window.sessionStorage.setItem(WORKER_WARNING_DISMISSED_KEY, '1')
    } catch {
      // Dismissed for this page view only.
    }
  }

  if (!data || !stalled || dismissed) {
    return null
  }

  return (
    <div className="px-4 pt-3">
      <Alert className="border-warn/30 bg-warn-tint">
        <AlertTriangle className="h-4 w-4 text-warn" />
        <AlertTitle className="flex items-start justify-between gap-3 text-warn">
          {t('workerHealth.title')}
          <button
            type="button"
            aria-label={t('workerHealth.dismiss')}
            onClick={dismiss}
            className="shrink-0 rounded-sm opacity-70 hover:opacity-100 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <X className="h-4 w-4" />
          </button>
        </AlertTitle>
        <AlertDescription className="text-warn">
          <p>{t('workerHealth.description', { count: data.jobs.queued })}</p>
          <p>
            {t('workerHealth.howToFix')}{' '}
            <a
              href={TROUBLESHOOTING_URL}
              target="_blank"
              rel="noopener noreferrer"
              className="inline-flex items-center font-medium underline underline-offset-2"
            >
              {t('workerHealth.viewDocs')}
              <ExternalLink className="ml-1 h-3 w-3" />
            </a>
          </p>
        </AlertDescription>
      </Alert>
    </div>
  )
}
