import type { SupabaseClient } from '@supabase/supabase-js'
import { ChatList } from '@/components/ChatList'
import { Drawer } from '@/components/shell/Drawer'
import type { ChatState } from '@/lib/chat-state'

type Props = { sb: SupabaseClient; chat: ChatState; onOpen: (id: string | null) => void }

/** The Chats page's thread list (§3.2.1); the conversation beside it is the shell's one chat column. */
export function Threads({ sb, chat, onOpen }: Props) {
  return (
    <aside className="hidden w-72 shrink-0 overflow-y-auto border-r bg-paper p-3 md:block">
      <ChatList sb={sb} chats={chat.chats} error={chat.error} selectedId={chat.chatId} onSelect={onOpen}
        onChanged={() => void chat.refresh()} />
    </aside>
  )
}

/** Phones: the thread list as a drawer; picking a thread closes it. */
export function ThreadsDrawer({ sb, chat, onOpen, open, onOpenChange }: Props & {
  open: boolean; onOpenChange: (open: boolean) => void
}) {
  return (
    <Drawer open={open} onOpenChange={onOpenChange} title="Threads" className="p-3 md:hidden">
      <ChatList sb={sb} chats={chat.chats} error={chat.error} selectedId={chat.chatId}
        onSelect={(id) => { onOpen(id); onOpenChange(false) }} onChanged={() => void chat.refresh()} />
    </Drawer>
  )
}
