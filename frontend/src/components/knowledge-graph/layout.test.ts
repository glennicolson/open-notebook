import { describe, expect, it } from 'vitest'
import { layoutGraph, nodeRadius } from './layout'

describe('layoutGraph', () => {
  const nodes = Array.from({ length: 30 }, (_, i) => ({ id: `n${i}` }))
  const edges = nodes.slice(1).map((n, i) => ({ source: `n${i}`, target: n.id }))

  it('places every node inside the box, deterministically', () => {
    const first = layoutGraph(nodes, edges, { width: 400, height: 200, margin: 10 })
    const second = layoutGraph(nodes, edges, { width: 400, height: 200, margin: 10 })
    expect(first.size).toBe(30)
    for (const [id, point] of first) {
      expect(point.x).toBeGreaterThanOrEqual(10 - 1e-6)
      expect(point.x).toBeLessThanOrEqual(390 + 1e-6)
      expect(point.y).toBeGreaterThanOrEqual(10 - 1e-6)
      expect(point.y).toBeLessThanOrEqual(190 + 1e-6)
      expect(second.get(id)).toEqual(point)
    }
  })

  it('keeps linked nodes closer than unlinked ones on average', () => {
    const pair = layoutGraph(
      [{ id: 'a' }, { id: 'b' }, { id: 'c' }, { id: 'd' }],
      [{ source: 'a', target: 'b' }],
      { width: 300, height: 300 }
    )
    const dist = (p: string, q: string) => {
      const a = pair.get(p)!
      const b = pair.get(q)!
      return Math.hypot(a.x - b.x, a.y - b.y)
    }
    expect(dist('a', 'b')).toBeLessThan(dist('c', 'd'))
  })

  it('handles empty, single and dangling-edge input', () => {
    expect(layoutGraph([], [], { width: 10, height: 10 }).size).toBe(0)
    const one = layoutGraph([{ id: 'x' }], [{ source: 'x', target: 'missing' }], {
      width: 100,
      height: 50,
    })
    expect(one.get('x')).toEqual({ x: 50, y: 25 })
  })

  it('sizes nodes by mentions', () => {
    expect(nodeRadius(1, 1)).toBe(6)
    expect(nodeRadius(1, 50)).toBeLessThan(nodeRadius(50, 50))
    expect(nodeRadius(50, 50)).toBe(14)
  })
})
