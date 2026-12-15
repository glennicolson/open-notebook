import { NextResponse } from 'next/server'

/**
 * Web Share Target fallback (ADR-040).
 *
 * Normally the service worker (public/sw.js) receives what is shared to the
 * installed app. When it is not running yet (first launch, or the browser
 * skipped it) the share lands here instead: the title, text and link are
 * passed on to Quick capture in the address, shortened, and files are
 * dropped with a note, because this server keeps nothing.
 */
const MAX_FIELD = 2000

function field(form: FormData, name: string): string {
  const value = form.get(name)
  return typeof value === 'string' ? value.slice(0, MAX_FIELD) : ''
}

export async function POST(request: Request) {
  const target = new URL('/capture', request.url)
  try {
    const form = await request.formData()
    for (const name of ['title', 'text', 'url']) {
      const value = field(form, name)
      if (value) target.searchParams.set(name, value)
    }
    if (form.getAll('files').some((value) => typeof value !== 'string')) {
      target.searchParams.set('files_dropped', '1')
    }
  } catch {
    target.searchParams.set('share_failed', '1')
  }
  return NextResponse.redirect(target, 303)
}

export function GET(request: Request) {
  return NextResponse.redirect(new URL('/capture', request.url), 303)
}
