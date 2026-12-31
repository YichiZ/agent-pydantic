import type { SupabaseClient } from '@supabase/supabase-js'
import { ChatList } from '@/components/ChatList'
import { Drawer } from '@/components/shell/Drawer'
import type { ChatState } from '@/lib/chat-state'
import { cn } from '@/lib/utils'

type Props = { sb: SupabaseClient; chat: ChatState; onOpen: (id: string | null) => void; open: boolean }

/** What the conversation header's Hide chats button controls. */
export const CHATS_PANEL = 'chats-panel'

/** The Chats page's list, right of the conversation (the shell's one chat column). Closed, it's `invisible` once the
 * width has moved, so nothing in it takes focus. */
export function Threads({ sb, chat, onOpen, open }: Props) {
  return (
    <div id={CHATS_PANEL} className={cn('hidden shrink-0 overflow-hidden transition-[width,visibility] duration-200 ease-out md:block',
      open ? 'w-68' : 'invisible w-0')}>
      <div className="h-full w-68 border-l bg-paper">
        <ChatList sb={sb} chats={chat.chats} error={chat.error} selectedId={chat.chatId} onSelect={onOpen}
          onChanged={() => void chat.refresh()} />
      </div>
    </div>
  )
}

/** Phones: the list as a drawer; picking a chat closes it. */
export function ThreadsDrawer({ sb, chat, onOpen, open, onOpenChange }: Props & { onOpenChange: (open: boolean) => void }) {
  return (
    <Drawer open={open} onOpenChange={onOpenChange} title="Chats" side="right" className="md:hidden">
      <ChatList sb={sb} chats={chat.chats} error={chat.error} selectedId={chat.chatId}
        onSelect={(id) => { onOpen(id); onOpenChange(false) }} onChanged={() => void chat.refresh()} />
    </Drawer>
  )
}
