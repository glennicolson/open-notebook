import { NextResponse } from 'next/server'
import type { NextRequest } from 'next/server'
import { newNonce, pageContentSecurityPolicy } from '@/lib/security-headers'

export function proxy(request: NextRequest) {
  const { pathname } = request.nextUrl

  // Redirect root to notebooks
  if (pathname === '/') {
    return NextResponse.redirect(new URL('/notebooks', request.url))
  }

  // Scripts run only with this response's nonce (see pageContentSecurityPolicy).
  // Next.js reads the nonce from the request's policy while it renders the
  // page, so both the request and the response carry it.
  const policy = pageContentSecurityPolicy(newNonce(), process.env.NODE_ENV === 'development')
  const requestHeaders = new Headers(request.headers)
  requestHeaders.set('Content-Security-Policy', policy)
  const response = NextResponse.next({ request: { headers: requestHeaders } })
  response.headers.set('Content-Security-Policy', policy)
  return response
}

export const config = {
  matcher: [
    '/((?!api|_next/static|_next/image|favicon.ico).*)',
  ],
}
