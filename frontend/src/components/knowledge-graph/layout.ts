/**
 * A small, dependency-free force layout for the knowledge graph view.
 *
 * Deterministic: nodes start on a spiral in the order given (most-mentioned
 * first, so they settle near the middle), then a fixed number of steps of
 * pairwise repulsion, spring attraction along edges and a pull to the centre
 * move them. Positions are finally scaled into the given box with a margin.
 */

export interface LayoutNode {
  id: string
  weight?: number
}

export interface LayoutEdge {
  source: string
  target: string
}

export interface Point {
  x: number
  y: number
}

export interface LayoutOptions {
  width: number
  height: number
  margin?: number
  iterations?: number
}

const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5))

export function layoutGraph(
  nodes: LayoutNode[],
  edges: LayoutEdge[],
  { width, height, margin = 24, iterations = 160 }: LayoutOptions
): Map<string, Point> {
  const result = new Map<string, Point>()
  const count = nodes.length
  if (count === 0) return result

  const index = new Map(nodes.map((node, i) => [node.id, i]))
  const xs = new Float64Array(count)
  const ys = new Float64Array(count)
  for (let i = 0; i < count; i++) {
    const radius = 10 * Math.sqrt(i + 0.5)
    xs[i] = radius * Math.cos(i * GOLDEN_ANGLE)
    ys[i] = radius * Math.sin(i * GOLDEN_ANGLE)
  }

  const links: Array<[number, number]> = []
  for (const edge of edges) {
    const a = index.get(edge.source)
    const b = index.get(edge.target)
    if (a !== undefined && b !== undefined && a !== b) links.push([a, b])
  }

  const ideal = 30
  const dx = new Float64Array(count)
  const dy = new Float64Array(count)
  for (let step = 0; step < iterations; step++) {
    const cooling = 1 - step / iterations
    dx.fill(0)
    dy.fill(0)
    for (let i = 0; i < count; i++) {
      for (let j = i + 1; j < count; j++) {
        let ddx = xs[i] - xs[j]
        let ddy = ys[i] - ys[j]
        let dist2 = ddx * ddx + ddy * ddy
        if (dist2 < 0.01) {
          // Coincident points: nudge apart along a fixed direction.
          ddx = 0.1 * ((i % 7) - 3) || 0.1
          ddy = 0.1 * ((j % 5) - 2) || 0.1
          dist2 = ddx * ddx + ddy * ddy
        }
        const force = (ideal * ideal) / dist2
        dx[i] += ddx * force
        dy[i] += ddy * force
        dx[j] -= ddx * force
        dy[j] -= ddy * force
      }
    }
    for (const [a, b] of links) {
      const ddx = xs[a] - xs[b]
      const ddy = ys[a] - ys[b]
      const dist = Math.sqrt(ddx * ddx + ddy * ddy) || 0.01
      const force = dist / ideal
      dx[a] -= ddx * force
      dy[a] -= ddy * force
      dx[b] += ddx * force
      dy[b] += ddy * force
    }
    const maxMove = 12 * cooling + 0.5
    for (let i = 0; i < count; i++) {
      dx[i] -= xs[i] * 0.02
      dy[i] -= ys[i] * 0.02
      const length = Math.sqrt(dx[i] * dx[i] + dy[i] * dy[i])
      if (length > 0) {
        const scale = Math.min(maxMove, length) / length
        xs[i] += dx[i] * scale
        ys[i] += dy[i] * scale
      }
    }
  }

  let minX = Infinity
  let maxX = -Infinity
  let minY = Infinity
  let maxY = -Infinity
  for (let i = 0; i < count; i++) {
    minX = Math.min(minX, xs[i])
    maxX = Math.max(maxX, xs[i])
    minY = Math.min(minY, ys[i])
    maxY = Math.max(maxY, ys[i])
  }
  const spanX = maxX - minX || 1
  const spanY = maxY - minY || 1
  const innerW = Math.max(1, width - 2 * margin)
  const innerH = Math.max(1, height - 2 * margin)
  const scale = Math.min(innerW / spanX, innerH / spanY)
  const offsetX = margin + (innerW - spanX * scale) / 2
  const offsetY = margin + (innerH - spanY * scale) / 2
  nodes.forEach((node, i) => {
    result.set(node.id, {
      x: count === 1 ? width / 2 : offsetX + (xs[i] - minX) * scale,
      y: count === 1 ? height / 2 : offsetY + (ys[i] - minY) * scale,
    })
  })
  return result
}

/** Node radius from its mention count: 4..14 px on a log scale. */
export function nodeRadius(mentions: number, maxMentions: number): number {
  if (maxMentions <= 1) return 6
  const ratio = Math.log1p(Math.max(0, mentions)) / Math.log1p(maxMentions)
  return 4 + 10 * Math.min(1, ratio)
}
