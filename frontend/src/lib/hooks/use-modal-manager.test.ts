/* eslint-disable @typescript-eslint/no-explicit-any */
import { renderHook, act } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { useModalManager } from './use-modal-manager'
import { useRouter, useSearchParams, usePathname } from 'next/navigation'

// Mock next/navigation
vi.mock('next/navigation', () => ({
  useRouter: vi.fn(),
  useSearchParams: vi.fn(),
  usePathname: vi.fn(),
}))

describe('useModalManager', () => {
  const pushMock = vi.fn()
  const pathnameMock = '/test-path'
  
  beforeEach(() => {
    vi.mocked(useRouter).mockReturnValue({ push: pushMock } as any)
    vi.mocked(usePathname).mockReturnValue(pathnameMock)
    pushMock.mockClear()
  })

  it('should return null modal state when no params present', () => {
    vi.mocked(useSearchParams).mockReturnValue(new URLSearchParams() as any)
    const { result } = renderHook(() => useModalManager())
    
    expect(result.current.modalType).toBeNull()
    expect(result.current.modalId).toBeNull()
    expect(result.current.isOpen).toBe(false)
  })

  it('should read modal state from URL params', () => {
    vi.mocked(useSearchParams).mockReturnValue(new URLSearchParams('modal=note&id=123') as any)
    const { result } = renderHook(() => useModalManager())
    
    expect(result.current.modalType).toBe('note')
    expect(result.current.modalId).toBe('123')
    expect(result.current.isOpen).toBe(true)
  })

  it('should call router.push when opening a modal', () => {
    vi.mocked(useSearchParams).mockReturnValue(new URLSearchParams() as any)
    const { result } = renderHook(() => useModalManager())
    
    act(() => {
      result.current.openModal('source', 'abc')
    })
    
    expect(pushMock).toHaveBeenCalledWith('/test-path?modal=source&id=abc', { scroll: false })
  })

  it('should call router.push when closing a modal', () => {
    vi.mocked(useSearchParams).mockReturnValue(new URLSearchParams('modal=note&id=123') as any)
    const { result } = renderHook(() => useModalManager())
    
    act(() => {
      result.current.closeModal()
    })
    
    expect(pushMock).toHaveBeenCalledWith('/test-path?', { scroll: false })
  })
  it('carries a passage highlight in the URL and reads it back', () => {
    vi.mocked(useSearchParams).mockReturnValue(new URLSearchParams('modal=note&id=1&hl=3-9') as any)
    const { result, rerender } = renderHook(() => useModalManager())
    expect(result.current.modalHighlight).toEqual({ start: 3, end: 9 })
    const first = result.current.modalHighlight
    rerender()
    expect(result.current.modalHighlight).toBe(first)

    act(() => {
      result.current.openModal('source', 'abc', { start: 120, end: 180 })
    })
    expect(pushMock).toHaveBeenLastCalledWith('/test-path?modal=source&id=abc&hl=120-180', { scroll: false })

    // Opening without a passage drops a stale highlight, and so does closing.
    act(() => {
      result.current.openModal('source', 'def')
    })
    expect(pushMock).toHaveBeenLastCalledWith('/test-path?modal=source&id=def', { scroll: false })
    act(() => {
      result.current.closeModal()
    })
    expect(pushMock).toHaveBeenLastCalledWith('/test-path?', { scroll: false })
  })

  it('ignores a malformed or empty highlight', () => {
    for (const value of ['abc', '9-3', '5-5', '-1-4', '1-2-3']) {
      vi.mocked(useSearchParams).mockReturnValue(new URLSearchParams(`modal=source&id=1&hl=${value}`) as any)
      const { result } = renderHook(() => useModalManager())
      expect(result.current.modalHighlight).toBeNull()
    }
  })
})
