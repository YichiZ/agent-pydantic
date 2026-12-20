// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { SupabaseClient } from '@supabase/supabase-js'

vi.mock('@/lib/chats', async (load) => ({ ...await load<typeof import('@/lib/chats')>(), listChats: vi.fn() }))

import { listChats, type Chat } from '@/lib/chats'
import { useChatState } from './chat-state'

const sb = {} as SupabaseClient
const chat = (id: string, title: string): Chat => ({ id, title, updated_at: '2026-12-01T00:00:00Z' })

afterEach(() => { cleanup(); vi.mocked(listChats).mockReset(); localStorage.clear() })

describe('useChatState', () => {
  it("loads the project's threads and names the active one", async () => {
    vi.mocked(listChats).mockResolvedValue([chat('a', 'Caching'), chat('b', 'Queues')])
    const { result } = renderHook(() => useChatState(sb, 'p1', 'u1'))
    await waitFor(() => expect(result.current.chats).toHaveLength(2))
    expect(listChats).toHaveBeenCalledWith(sb, 'p1')
    expect(result.current.active).toBeNull()
    act(() => result.current.select('b'))
    expect(result.current.chatId).toBe('b')
    expect(result.current.active?.title).toBe('Queues')
  })

  it('refresh re-reads the list, so a new or renamed thread shows on every surface', async () => {
    vi.mocked(listChats).mockResolvedValueOnce([]).mockResolvedValueOnce([chat('a', 'New thread')])
    const { result } = renderHook(() => useChatState(sb, 'p1', 'u1'))
    await waitFor(() => expect(listChats).toHaveBeenCalledTimes(1))
    await act(async () => { await result.current.refresh() })
    expect(result.current.chats.map((c) => c.title)).toEqual(['New thread'])
  })

  it('keeps a load error for the thread list to show', async () => {
    vi.mocked(listChats).mockRejectedValue(new Error('offline'))
    const { result } = renderHook(() => useChatState(sb, 'p1', 'u1'))
    await waitFor(() => expect(result.current.error).toBe('offline'))
  })

  it('reopens the last thread of this user and project after a reload, if it still exists', async () => {
    vi.mocked(listChats).mockResolvedValue([chat('a', 'Caching'), chat('b', 'Queues')])
    const first = renderHook(() => useChatState(sb, 'p1', 'u1', true))
    act(() => first.result.current.select('b'))
    first.unmount()
    const again = renderHook(() => useChatState(sb, 'p1', 'u1', true))
    expect(again.result.current.chatId).toBe('b')
    await waitFor(() => expect(again.result.current.active?.title).toBe('Queues'))
    expect(renderHook(() => useChatState(sb, 'p2', 'u1', true)).result.current.chatId).toBeNull()
    expect(renderHook(() => useChatState(sb, 'p1', 'u2', true)).result.current.chatId).toBeNull()
    expect(renderHook(() => useChatState(sb, 'p1', 'u1', false)).result.current.chatId).toBeNull()  // the Chats URL decides
  })

  it('opens a new chat when the remembered thread is gone, and forgets a thread left for a new chat', async () => {
    vi.mocked(listChats).mockResolvedValue([chat('a', 'Caching')])
    const first = renderHook(() => useChatState(sb, 'p1', 'u1', true))
    act(() => first.result.current.select('gone'))
    first.unmount()
    const again = renderHook(() => useChatState(sb, 'p1', 'u1', true))
    await waitFor(() => expect(again.result.current.chatId).toBeNull())
    act(() => again.result.current.select('a'))
    act(() => again.result.current.select(null))
    again.unmount()
    expect(renderHook(() => useChatState(sb, 'p1', 'u1', true)).result.current.chatId).toBeNull()
  })
})
