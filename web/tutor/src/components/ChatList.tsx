import { useId, useState, type FormEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { MoreHorizontal, Pencil, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuTrigger } from '@/components/ui/menu'
import { cn } from '@/lib/utils'
import { deleteChat, groupChats, renameChat, TITLE_MAX, type Chat } from '@/lib/chats'

/** A rename or delete waiting for the user to confirm. */
export type ChatEdit = { kind: 'rename' | 'delete'; chat: Chat } | null

type Props = {
  sb: SupabaseClient
  chats: Chat[]
  error?: string
  selectedId: string | null
  onSelect: (id: string | null) => void
  /** A chat was renamed or deleted: re-read the list. */
  onChanged: () => void
}

const ROW_BUTTON = 'rounded-lg outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-inset'

/** The project's chats by day (from its chat state); each row's menu renames or deletes it. */
export function ChatList({ sb, chats, error, selectedId, onSelect, onChanged }: Props) {
  const [edit, setEdit] = useState<ChatEdit>(null)
  const id = useId()
  return (
    <nav aria-label="Threads" className="flex h-full min-h-0 flex-col">
      <h2 className="flex h-12 shrink-0 items-center px-4 text-sm font-medium text-ink">Chats</h2>
      <div className="flex min-h-0 flex-1 flex-col gap-5 overflow-y-auto px-2 pt-1 pb-4">
        {error && <p role="alert" className="px-2 text-sm text-destructive">{error}</p>}
        {!error && chats.length === 0 && (
          <p className="px-2 text-sm leading-relaxed text-graphite">No chats yet. Ask a question and it stays here to come back to.</p>
        )}
        {groupChats(chats).map((group, i) => (
          <section key={group.label} aria-labelledby={`${id}-${i}`}>
            <h3 id={`${id}-${i}`} className="px-2 pb-1 text-xs text-graphite">{group.label}</h3>
            <ul className="flex flex-col gap-px">
              {group.chats.map((chat) => (
                <ChatRow key={chat.id} chat={chat} selected={chat.id === selectedId} onSelect={onSelect} onEdit={setEdit} />
              ))}
            </ul>
          </section>
        ))}
      </div>
      <ChatEditDialog sb={sb} edit={edit} onClose={() => setEdit(null)} onDone={(deleted) => {
        if (deleted && deleted === selectedId) onSelect(null)
        onChanged()
      }} />
    </nav>
  )
}

function ChatRow({ chat, selected, onSelect, onEdit }: {
  chat: Chat; selected: boolean; onSelect: (id: string) => void; onEdit: (edit: ChatEdit) => void
}) {
  return (
    <li className={cn('group flex items-center rounded-lg transition-colors',
      selected ? 'bg-pine/[0.08]' : 'hover:bg-ink/[0.045] has-aria-expanded:bg-ink/[0.045]')}>
      <button type="button" onClick={() => onSelect(chat.id)} aria-current={selected} title={chat.title}
        className={cn(ROW_BUTTON, 'h-10 min-w-0 flex-1 truncate pl-2 text-left text-sm text-ink md:h-8', selected && 'font-medium')}>
        {chat.title}
      </button>
      <DropdownMenu>
        {/* Shown on hover or keyboard focus; always for the selected row and on touch screens. */}
        <DropdownMenuTrigger aria-label={`More for ${chat.title}`} title="More"
          className={cn(ROW_BUTTON, 'grid size-10 shrink-0 place-items-center text-graphite opacity-0 hover:text-ink md:size-8',
            'group-hover:opacity-100 group-focus-within:opacity-100 aria-expanded:opacity-100 [@media(hover:none)]:opacity-100',
            selected && 'opacity-100')}>
          <MoreHorizontal className="size-4" />
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="min-w-36"><ChatMenuItems chat={chat} onEdit={onEdit} /></DropdownMenuContent>
      </DropdownMenu>
    </li>
  )
}

/** Rename and Delete, for a row's menu and the conversation header's. */
export function ChatMenuItems({ chat, onEdit }: { chat: Chat; onEdit: (edit: ChatEdit) => void }) {
  return <>
    <DropdownMenuItem onSelect={() => onEdit({ kind: 'rename', chat })}><Pencil />Rename</DropdownMenuItem>
    <DropdownMenuItem onSelect={() => onEdit({ kind: 'delete', chat })}
      className="text-red-pencil data-highlighted:bg-red-pencil/[0.07] [&_svg]:text-red-pencil"><Trash2 />Delete</DropdownMenuItem>
  </>
}

/** Rename or delete one chat. `onDone(deletedId)`: the change is saved; the id is set for a delete. */
export function ChatEditDialog({ sb, edit, onClose, onDone }: {
  sb: SupabaseClient; edit: ChatEdit; onClose: () => void; onDone: (deletedId: string | null) => void
}) {
  const [newTitle, setNewTitle] = useState('')
  const [error, setError] = useState('')
  const [shown, setShown] = useState<ChatEdit>(null)
  // Reset the form when a new edit opens (render-time sync, no effect).
  if (edit !== shown) {
    setShown(edit)
    setNewTitle(edit?.chat.title ?? '')
    setError('')
  }

  async function confirm(e: FormEvent) {
    e.preventDefault()
    if (!edit) return
    try {
      if (edit.kind === 'rename') await renameChat(sb, edit.chat.id, newTitle)
      else await deleteChat(sb, edit.chat.id)
      onClose()
      onDone(edit.kind === 'delete' ? edit.chat.id : null)
    } catch (err) {
      setError((err as Error).message)
    }
  }

  return (
    <Dialog open={edit !== null} onOpenChange={(o) => { if (!o) onClose() }}>
      <DialogContent>
        <form onSubmit={confirm} className="flex flex-col gap-4">
          <DialogHeader>
            <DialogTitle>{edit?.kind === 'rename' ? 'Rename chat' : 'Delete chat?'}</DialogTitle>
            <DialogDescription>
              {edit?.kind === 'rename'
                ? `Up to ${TITLE_MAX} characters.`
                : `"${edit?.chat.title}" and its messages will be deleted. This can't be undone. Quiz scores are kept.`}
            </DialogDescription>
          </DialogHeader>
          {edit?.kind === 'rename' && (
            <div className="flex flex-col gap-2">
              <Label htmlFor="chat-title">Title</Label>
              <Input id="chat-title" value={newTitle} maxLength={TITLE_MAX} required autoFocus
                onChange={(e) => setNewTitle(e.target.value)} />
            </div>
          )}
          {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
          <DialogFooter>
            <Button type="button" variant="outline" onClick={onClose}>Cancel</Button>
            <Button type="submit" variant={edit?.kind === 'delete' ? 'destructive' : 'default'}>
              {edit?.kind === 'rename' ? 'Save' : 'Delete'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
