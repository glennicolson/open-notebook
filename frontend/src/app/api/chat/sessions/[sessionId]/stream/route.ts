import type { NextRequest } from 'next/server'
import { sseProxy } from '../../../../_sse-proxy'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

// Follow an answer still being generated in the background (ADR-031): the
// frames so far, then the rest. Notebook and Library Chat sessions share it.
export async function GET(
  req: NextRequest,
  { params }: { params: Promise<{ sessionId: string }> }
) {
  const { sessionId } = await params
  const from = Number(req.nextUrl.searchParams.get('from_frame') || '0')
  const fromFrame = Number.isFinite(from) && from > 0 ? Math.floor(from) : 0
  return sseProxy(
    req,
    `/api/chat/sessions/${encodeURIComponent(sessionId)}/stream?from_frame=${fromFrame}`,
    'GET'
  )
}
