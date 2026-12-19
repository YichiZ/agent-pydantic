// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { SupabaseClient } from '@supabase/supabase-js'

vi.mock('@/lib/chats', async (load) => ({ ...await load<typeof import('@/lib/chats')>(), listChats: vi.fn() }))

import { listChats, type Chat } from '@/lib/chats'
import { useChatState } from './chat-state'

const sb = {} as SupabaseClient
const chat = (id: string, title: string): Chat => ({ id, title, updated_at: '2026-12-01T00:00:00Z' })

afterEach(() => { cleanup(); vi.mocked(listChats).mockReset() })

describe('useChatState', () => {
  it("loads the project's threads and names the active one", async () => {
    vi.mocked(listChats).mockResolvedValue([chat('a', 'Caching'), chat('b', 'Queues')])
    const { result } = renderHook(() => useChatState(sb, 'p1'))
    await waitFor(() => expect(result.current.chats).toHaveLength(2))
    expect(listChats).toHaveBeenCalledWith(sb, 'p1')
    expect(result.current.active).toBeNull()
    act(() => result.current.select('b'))
    expect(result.current.chatId).toBe('b')
    expect(result.current.active?.title).toBe('Queues')
  })

  it('refresh re-reads the list, so a new or renamed thread shows on every surface', async () => {
    vi.mocked(listChats).mockResolvedValueOnce([]).mockResolvedValueOnce([chat('a', 'New thread')])
    const { result } = renderHook(() => useChatState(sb, 'p1'))
    await waitFor(() => expect(listChats).toHaveBeenCalledTimes(1))
    await act(async () => { await result.current.refresh() })
    expect(result.current.chats.map((c) => c.title)).toEqual(['New thread'])
  })

  it('keeps a load error for the thread list to show', async () => {
    vi.mocked(listChats).mockRejectedValue(new Error('offline'))
    const { result } = renderHook(() => useChatState(sb, 'p1'))
    await waitFor(() => expect(result.current.error).toBe('offline'))
  })
})
