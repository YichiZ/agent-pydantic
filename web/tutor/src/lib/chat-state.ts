import { useCallback, useEffect, useRef, useState } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { listChats, type Chat } from './chats'
import { PREFS, readPref, removePref, writePref } from './prefs'

/** One project's chat state (design doc §3.2): the active thread and the thread list. The Chats page and the docked
 * chat are the same mounted ChatPane fed from this, so they show the same thread, draft, chips and quiz state. The
 * active thread is remembered per user and project; with `restore` (the docked chat, not the Chats page, whose URL
 * names the thread) a reload reopens it, or a new chat if it's gone from the list. */
export function useChatState(sb: SupabaseClient, projectId: string, userId: string, restore = false) {
  const key = `${PREFS.lastChat}.${userId}.${projectId}`
  const [chatId, select] = useState<string | null>(() => (restore ? readPref(key) : null))
  const unchecked = useRef(chatId)  // the restored thread, until the first list says whether it still exists
  const [chats, setChats] = useState<Chat[]>([])
  const [error, setError] = useState('')

  useEffect(() => { if (chatId) writePref(key, chatId); else removePref(key) }, [key, chatId])

  const refresh = useCallback(async () => {
    try {
      const rows = await listChats(sb, projectId)
      setChats(rows)
      const restored = unchecked.current
      unchecked.current = null
      if (restored && !rows.some((c) => c.id === restored)) select((id) => (id === restored ? null : id))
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
