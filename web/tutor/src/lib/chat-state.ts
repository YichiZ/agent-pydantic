import { useCallback, useEffect, useState } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { listChats, type Chat } from './chats'

/** One project's chat state (design doc §3.2): the active thread and the thread list. The Chats page and the docked
 * chat are the same mounted ChatPane fed from this, so they show the same thread, draft, chips and quiz state. */
export function useChatState(sb: SupabaseClient, projectId: string) {
  const [chatId, select] = useState<string | null>(null)
  const [chats, setChats] = useState<Chat[]>([])
  const [error, setError] = useState('')

  const refresh = useCallback(async () => {
    try {
      setChats(await listChats(sb, projectId))
      setError('')
    } catch (e) {
      setError((e as Error).message)
    }
  }, [sb, projectId])

  useEffect(() => { void refresh() }, [refresh])

  const active = chats.find((c) => c.id === chatId) ?? null
  return { chatId, select, chats, active, refresh, error }
}

export type ChatState = ReturnType<typeof useChatState>
