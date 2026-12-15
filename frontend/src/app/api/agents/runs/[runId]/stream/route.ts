import type { NextRequest } from 'next/server'
import { sseProxy } from '../../../../_sse-proxy'

export const runtime = 'nodejs'
export const dynamic = 'force-dynamic'

// One agent turn as server-sent events. A route handler, not the rewrite
// proxy, so frames reach the browser as they are written.
export async function POST(
  req: NextRequest,
  { params }: { params: Promise<{ runId: string }> }
) {
  const { runId } = await params
  return sseProxy(req, `/api/agents/runs/${encodeURIComponent(runId)}/stream`)
}
