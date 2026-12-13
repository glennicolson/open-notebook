import type { NextRequest } from 'next/server'
import { sseProxy } from '../../../_sse-proxy'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

// Same frames as the notebook chat stream, so it shares the SSE proxy: the
// /api/* rewrite would buffer (gzip) the answer until it is complete.
export async function POST(req: NextRequest) {
  return sseProxy(req, '/api/library-chat/execute/stream')
}
