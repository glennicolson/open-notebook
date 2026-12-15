'use client'

import { useEffect } from 'react'

/**
 * Registers public/sw.js (app shell cache, offline page, share target).
 * Skipped in development, where Next rebuilds files constantly and a cached
 * shell would only get in the way. `NEXT_PUBLIC_DISABLE_SERVICE_WORKER=true`
 * turns it off and removes a worker registered before.
 */
export function ServiceWorkerRegistrar() {
  useEffect(() => {
    if (typeof navigator === 'undefined' || !('serviceWorker' in navigator)) return
    const disabled =
      process.env.NODE_ENV !== 'production' || process.env.NEXT_PUBLIC_DISABLE_SERVICE_WORKER === 'true'
    if (disabled) {
      void navigator.serviceWorker
        .getRegistrations()
        .then((registrations) => registrations.forEach((r) => void r.unregister()))
        .catch(() => undefined)
      return
    }
    // Service workers need a secure context (HTTPS or localhost).
    if (!window.isSecureContext) return
    const register = () => {
      void navigator.serviceWorker.register('/sw.js', { scope: '/' }).catch(() => undefined)
    }
    if (document.readyState === 'complete') register()
    else window.addEventListener('load', register, { once: true })
  }, [])
  return null
}
