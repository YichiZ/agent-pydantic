import { useState, type FormEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { cn } from '@/lib/utils'
import { deleteChat, renameChat, TITLE_MAX, type Chat } from '@/lib/chats'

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

/** The thread list (from the project's chat state); rows rename and delete in place. */
export function ChatList({ sb, chats, error, selectedId, onSelect, onChanged }: Props) {
  const [edit, setEdit] = useState<ChatEdit>(null)
  return (
    <nav aria-label="Threads" className="flex flex-col gap-2">
      <Button variant="outline" className="justify-start bg-white" onClick={() => onSelect(null)}><Plus />New chat</Button>
      {error && <p role="alert" className="text-sm text-destructive">{error}</p>}
      {!error && chats.length === 0 && <p className="px-2.5 py-1 text-sm text-muted-foreground">Your chats will appear here.</p>}
      <ul className="flex flex-col gap-1">
        {chats.map((chat) => {
          const selected = chat.id === selectedId
          // Row actions show on hover or keyboard focus; always for the selected row and on touch screens.
          const actions = cn('text-graphite opacity-0 group-hover:opacity-100 group-focus-within:opacity-100',
            '[@media(hover:none)]:opacity-100', selected && 'opacity-100')
          return (
            <li key={chat.id} className={cn('group flex items-center gap-0.5 rounded-md border pr-0.5 transition-colors',
              selected ? 'border-border bg-white shadow-xs' : 'border-transparent hover:bg-muted/70')}>
              <button type="button" onClick={() => onSelect(chat.id)} aria-current={selected}
                className={cn('min-w-0 flex-1 truncate rounded-md px-2 py-1.5 text-left text-sm text-ink',
                  'outline-none focus-visible:ring-2 focus-visible:ring-ring', selected && 'font-medium')}>
                {chat.title}
              </button>
              <Button size="icon-sm" variant="ghost" aria-label={`Rename ${chat.title}`} className={actions}
                onClick={() => setEdit({ kind: 'rename', chat })}><Pencil /></Button>
              <Button size="icon-sm" variant="ghost" aria-label={`Delete ${chat.title}`} className={actions}
                onClick={() => setEdit({ kind: 'delete', chat })}><Trash2 /></Button>
            </li>
          )
        })}
      </ul>
      <ChatEditDialog sb={sb} edit={edit} onClose={() => setEdit(null)} onDone={(deleted) => {
        if (deleted && deleted === selectedId) onSelect(null)
        onChanged()
      }} />
    </nav>
  )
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
