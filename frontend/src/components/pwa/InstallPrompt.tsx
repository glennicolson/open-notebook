'use client'

import { useEffect, useState } from 'react'
import { Download, Share, X } from 'lucide-react'

import { Button } from '@/components/ui/button'
import { useTranslation } from '@/lib/hooks/use-translation'

interface BeforeInstallPromptEvent extends Event {
  prompt(): Promise<void>
  userChoice: Promise<{ outcome: 'accepted' | 'dismissed' }>
}

const DISMISSED_KEY = 'install-prompt-dismissed'

function isStandalone(): boolean {
  if (typeof window === 'undefined') return false
  return (
    window.matchMedia?.('(display-mode: standalone)').matches ||
    (navigator as unknown as { standalone?: boolean }).standalone === true
  )
}

function isIos(): boolean {
  if (typeof navigator === 'undefined') return false
  const ua = navigator.userAgent
  // iPadOS reports itself as a Mac with touch.
  return /iphone|ipad|ipod/i.test(ua) || (/macintosh/i.test(ua) && navigator.maxTouchPoints > 1)
}

/**
 * Offers to install the app: Chrome/Edge/Android use the browser's own
 * prompt; iPhone and iPad have none, so they get the Share → "Add to Home
 * Screen" hint. Dismissal is remembered in this browser.
 */
export function InstallPrompt() {
  const { t } = useTranslation()
  const [deferred, setDeferred] = useState<BeforeInstallPromptEvent | null>(null)
  const [showIosHint, setShowIosHint] = useState(false)

  useEffect(() => {
    if (isStandalone()) return
    let dismissed = false
    try {
      dismissed = localStorage.getItem(DISMISSED_KEY) === '1'
    } catch {
      // storage blocked
    }
    if (dismissed) return
    const onPrompt = (event: Event) => {
      event.preventDefault()
      setDeferred(event as BeforeInstallPromptEvent)
    }
    const onInstalled = () => setDeferred(null)
    window.addEventListener('beforeinstallprompt', onPrompt)
    window.addEventListener('appinstalled', onInstalled)
    const timer = isIos() && window.isSecureContext ? setTimeout(() => setShowIosHint(true), 0) : null
    return () => {
      window.removeEventListener('beforeinstallprompt', onPrompt)
      window.removeEventListener('appinstalled', onInstalled)
      if (timer) clearTimeout(timer)
    }
  }, [])

  const dismiss = () => {
    setDeferred(null)
    setShowIosHint(false)
    try {
      localStorage.setItem(DISMISSED_KEY, '1')
    } catch {
      // storage blocked
    }
  }

  if (!deferred && !showIosHint) return null

  return (
    <div
      role="dialog"
      aria-label={t('voice.install.title')}
      className="fixed inset-x-3 bottom-[calc(4.5rem+env(safe-area-inset-bottom))] z-50 flex items-start gap-3 rounded-lg border bg-card p-3 shadow-lg md:bottom-4 md:left-auto md:right-4 md:w-96"
    >
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src="/icons/icon-96.png" alt="" className="h-10 w-10 rounded-md" />
      <div className="min-w-0 flex-1 space-y-2">
        <p className="text-sm font-medium">{t('voice.install.title')}</p>
        {deferred ? (
          <>
            <p className="text-xs text-muted-foreground">{t('voice.install.description')}</p>
            <Button
              size="sm"
              onClick={async () => {
                await deferred.prompt()
                await deferred.userChoice.catch(() => undefined)
                setDeferred(null)
              }}
            >
              <Download className="h-4 w-4" />
              {t('voice.install.install')}
            </Button>
          </>
        ) : (
          <p className="text-xs text-muted-foreground">
            {t('voice.install.iosHintBefore')} <Share className="inline h-3.5 w-3.5" aria-label="Share" />{' '}
            {t('voice.install.iosHintAfter')}
          </p>
        )}
      </div>
      <Button variant="ghost" size="sm" className="h-7 px-2" onClick={dismiss} aria-label={t('voice.install.dismiss')}>
        <X className="h-4 w-4" />
      </Button>
    </div>
  )
}
