import { useEffect, useState, type FormEvent } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Pencil, Plus, Trash2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { cn } from '@/lib/utils'
import { deleteChat, listChats, renameChat, TITLE_MAX, type Chat } from '@/lib/chats'

type Props = {
  sb: SupabaseClient
  projectId: string
  selectedId: string | null
  onSelect: (id: string | null) => void
  /** Bump to re-read the list (a send created a chat or moved one to the top). */
  refreshKey?: number
}

type Pending = { kind: 'rename' | 'delete'; chat: Chat } | null

export function ChatList({ sb, projectId, selectedId, onSelect, refreshKey }: Props) {
  const [chats, setChats] = useState<Chat[]>([])
  const [error, setError] = useState('')
  const [pending, setPending] = useState<Pending>(null)
  const [newTitle, setNewTitle] = useState('')
  const [dialogError, setDialogError] = useState('')

  async function load() {
    try {
      setChats(await listChats(sb, projectId))
      setError('')
    } catch (e) {
      setError((e as Error).message)
    }
  }

  useEffect(() => {
    let live = true
    listChats(sb, projectId)
      .then((rows) => { if (live) { setChats(rows); setError('') } })
      .catch((e: Error) => { if (live) setError(e.message) })
    return () => { live = false }
  }, [sb, projectId, refreshKey])

  function open(kind: 'rename' | 'delete', chat: Chat) {
    setPending({ kind, chat })
    setNewTitle(chat.title)
    setDialogError('')
  }

  async function confirm(e: FormEvent) {
    e.preventDefault()
    if (!pending) return
    try {
      if (pending.kind === 'rename') {
        await renameChat(sb, pending.chat.id, newTitle)
      } else {
        await deleteChat(sb, pending.chat.id)
        if (selectedId === pending.chat.id) onSelect(null)
      }
      setPending(null)
      await load()
    } catch (err) {
      setDialogError((err as Error).message)
    }
  }

  return (
    <nav aria-label="Chats" className="flex flex-col gap-2">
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
                onClick={() => open('rename', chat)}><Pencil /></Button>
              <Button size="icon-sm" variant="ghost" aria-label={`Delete ${chat.title}`} className={actions}
                onClick={() => open('delete', chat)}><Trash2 /></Button>
            </li>
          )
        })}
      </ul>

      <Dialog open={pending !== null} onOpenChange={(o) => { if (!o) setPending(null) }}>
        <DialogContent>
          <form onSubmit={confirm} className="flex flex-col gap-4">
            <DialogHeader>
              <DialogTitle>{pending?.kind === 'rename' ? 'Rename chat' : 'Delete chat?'}</DialogTitle>
              <DialogDescription>
                {pending?.kind === 'rename'
                  ? `Up to ${TITLE_MAX} characters.`
                  : `"${pending?.chat.title}" and its messages will be deleted. This can't be undone. Quiz scores are kept.`}
              </DialogDescription>
            </DialogHeader>
            {pending?.kind === 'rename' && (
              <div className="flex flex-col gap-2">
                <Label htmlFor="chat-title">Title</Label>
                <Input id="chat-title" value={newTitle} maxLength={TITLE_MAX} required autoFocus
                  onChange={(e) => setNewTitle(e.target.value)} />
              </div>
            )}
            {dialogError && <p role="alert" className="text-sm text-destructive">{dialogError}</p>}
            <DialogFooter>
              <Button type="button" variant="outline" onClick={() => setPending(null)}>Cancel</Button>
              <Button type="submit" variant={pending?.kind === 'delete' ? 'destructive' : 'default'}>
                {pending?.kind === 'rename' ? 'Save' : 'Delete'}
              </Button>
            </DialogFooter>
          </form>
        </DialogContent>
      </Dialog>
    </nav>
  )
}
