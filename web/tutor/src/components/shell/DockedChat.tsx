import { useEffect, useRef, useState, type CSSProperties, type KeyboardEvent, type PointerEvent, type ReactNode } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import {
  ArrowUpRight, Check, ChevronDown, MessageCircle, Minus, MoreHorizontal, PanelRightClose, PanelRightOpen, Plus, X,
} from 'lucide-react'
import { ChatEditDialog, ChatMenuItems, type ChatEdit } from '@/components/ChatList'
import {
  DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuLabel, DropdownMenuSeparator, DropdownMenuTrigger,
} from '@/components/ui/menu'
import type { ChatState } from '@/lib/chat-state'
import { PREFS, readJson, readPref, writePref } from '@/lib/prefs'
import { cn } from '@/lib/utils'
import { CHATS_PANEL } from '@/pages/Chats'
import { FOCUS } from '@/pages/landing/styles'

export const DOCK_MIN = 320
export const DOCK_MAX = 560
export const DOCK_DEFAULT = 400
const clamp = (w: number) => Math.round(Math.min(DOCK_MAX, Math.max(DOCK_MIN, w)))

/** Docked chat width and minimized state, remembered (§3.2.2); "open minimized" from Settings wins at load. */
export function useDockPrefs() {
  const [saved] = useState(() => readJson(PREFS.dock, { width: DOCK_DEFAULT, minimized: false }))
  const [startMinimized, setStart] = useState(() => readPref(PREFS.dockStartMinimized) === '1')
  const [width, setW] = useState(() => clamp(Number(saved.width) || DOCK_DEFAULT))
  const [minimized, setM] = useState(() => startMinimized || saved.minimized === true)
  const persist = (w: number, m: boolean) => writePref(PREFS.dock, JSON.stringify({ width: w, minimized: m }))
  return {
    width, minimized, startMinimized,
    setWidth: (w: number) => { const c = clamp(w); setW(c); persist(c, minimized) },
    setMinimized: (m: boolean) => { setM(m); persist(width, m) },
    setStartMinimized: (on: boolean) => { setStart(on); writePref(PREFS.dockStartMinimized, on ? '1' : '0') },
  }
}
export type DockPrefs = ReturnType<typeof useDockPrefs>

const ICON = cn('grid size-8 shrink-0 place-items-center rounded-lg text-graphite transition-colors hover:bg-ink/[0.05]',
  'hover:text-ink aria-expanded:bg-ink/[0.05] [&>svg]:size-4', FOCUS)

type Props = {
  sb: SupabaseClient
  chat: ChatState
  /** Docked (KB, Plan, Settings, Profile) or the Chats page's full conversation. */
  docked: boolean
  /** Below lg, the docked chat is a drawer (tablet) or full-screen sheet (phone) while open. */
  sheetOpen: boolean
  onCloseSheet: () => void
  dock: DockPrefs
  /** Open a thread (or a new chat): on Chats this changes the URL, docked it doesn't. */
  onOpen: (id: string | null) => void
  onExpand: () => void
  /** The Chats page's list on the right: shown or not, and the header button that toggles it. */
  chatsOpen: boolean
  onToggleChats: () => void
  children: ReactNode
}

/** The one chat column: the Chats page's conversation, or the docked chat beside the other pages (§3.2.2). The same
 * mounted ChatPane is inside both, so the thread, draft and quiz carry across pages and Expand. */
export function ChatColumn({ sb, chat, docked, sheetOpen, onCloseSheet, dock, onOpen, onExpand, chatsOpen, onToggleChats, children }: Props) {
  const [edit, setEdit] = useState<ChatEdit>(null)
  const title = chat.active?.title ?? 'New chat'
  const header = useRef<HTMLElement>(null)
  // The sheet takes focus when it opens and gives it back to what opened it when it closes.
  useEffect(() => {
    if (!docked || !sheetOpen) return
    const opener = document.activeElement as HTMLElement | null
    header.current?.querySelector('button')?.focus()
    return () => opener?.focus?.()
  }, [docked, sheetOpen])
  const style = { '--dock-w': `${dock.width}px` } as CSSProperties
  return (
    <section aria-label={docked ? 'Docked chat' : 'Chat'} style={style}
      role={docked && sheetOpen ? 'dialog' : undefined} aria-modal={docked && sheetOpen ? true : undefined}
      onKeyDown={(e) => { if (docked && sheetOpen && e.key === 'Escape') onCloseSheet() }}
      className={cn('relative min-w-0 flex-col bg-card', !docked ? 'flex flex-1' : [
        sheetOpen ? 'fixed inset-0 z-40 flex md:left-auto md:w-[min(26rem,85vw)] md:border-l md:shadow-2xl' : 'hidden',
        'lg:relative lg:z-auto lg:w-(--dock-w) lg:shrink-0 lg:border-l lg:shadow-none',
        dock.minimized ? 'lg:hidden' : 'lg:flex',
      ])}>
      {docked && <ResizeHandle width={dock.width} onWidth={dock.setWidth} />}
      <header ref={header} className={cn('flex h-12 shrink-0 items-center gap-0.5 border-b px-2', !docked && 'hidden px-4 md:flex')}>
        {docked ? <ThreadMenu chat={chat} title={title} onOpen={onOpen} /> : (
          <h2 className="min-w-0 flex-1 truncate px-1 text-sm font-medium text-ink">{title}</h2>
        )}
        {docked && <button type="button" className={ICON} aria-label="New chat" title="New chat" onClick={() => onOpen(null)}>
          <Plus /></button>}
        {chat.active && (
          <DropdownMenu>
            <DropdownMenuTrigger className={ICON} aria-label="Chat actions" title="Chat actions"><MoreHorizontal /></DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="min-w-36"><ChatMenuItems chat={chat.active} onEdit={setEdit} /></DropdownMenuContent>
          </DropdownMenu>
        )}
        {!docked && <>
          <button type="button" onClick={() => onOpen(null)}
            className={cn(ICON, 'flex w-auto items-center gap-1.5 px-2 text-sm')}><Plus aria-hidden="true" />New chat</button>
          <button type="button" className={cn(ICON, 'not-hover:aria-expanded:bg-transparent')} aria-expanded={chatsOpen} aria-controls={CHATS_PANEL} onClick={onToggleChats}
            aria-label={chatsOpen ? 'Hide chats' : 'Show chats'} title={chatsOpen ? 'Hide chats' : 'Show chats'}>
            {chatsOpen ? <PanelRightClose /> : <PanelRightOpen />}</button>
        </>}
        {docked && <>
          <button type="button" className={ICON} aria-label="Expand" title="Open in Chats" onClick={onExpand}><ArrowUpRight /></button>
          <button type="button" className={cn(ICON, 'hidden lg:grid')} aria-label="Minimize" title="Minimize"
            onClick={() => dock.setMinimized(true)}><Minus /></button>
          <button type="button" className={cn(ICON, 'lg:hidden')} aria-label="Close chat" title="Close" onClick={onCloseSheet}>
            <X /></button>
        </>}
      </header>
      {children}
      <ChatEditDialog sb={sb} edit={edit} onClose={() => setEdit(null)} onDone={(deleted) => {
        if (deleted && deleted === chat.chatId) onOpen(null)
        void chat.refresh()
      }} />
    </section>
  )
}

/** The docked header's title: a menu of the project's threads. */
function ThreadMenu({ chat, title, onOpen }: { chat: ChatState; title: string; onOpen: (id: string | null) => void }) {
  return (
    <DropdownMenu>
      <DropdownMenuTrigger aria-label={`Thread: ${title}`}
        className={cn('mr-auto flex h-8 min-w-0 items-center gap-1 rounded-lg px-2 text-sm font-medium text-ink',
          'hover:bg-ink/[0.05] aria-expanded:bg-ink/[0.05]', FOCUS)}>
        <span className="truncate">{title}</span><ChevronDown aria-hidden="true" className="size-3.5 shrink-0 text-graphite" />
      </DropdownMenuTrigger>
      <DropdownMenuContent align="start" className="max-h-80 w-72 overflow-y-auto">
        <DropdownMenuItem onSelect={() => onOpen(null)}><Plus />New chat</DropdownMenuItem>
        {chat.chats.length > 0 && <><DropdownMenuSeparator /><DropdownMenuLabel>Recent</DropdownMenuLabel></>}
        {chat.chats.map((c) => (
          <DropdownMenuItem key={c.id} onSelect={() => onOpen(c.id)}>
            <span className="min-w-0 flex-1 truncate">{c.title}</span>
            {c.id === chat.chatId && <Check aria-label="Open" className="!text-pine" />}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  )
}

/** Drag or arrow keys on the dock's left edge: 320–560 px. */
function ResizeHandle({ width, onWidth }: { width: number; onWidth: (w: number) => void }) {
  const [drag, setDrag] = useState<{ x: number; w: number } | null>(null)
  const onDown = (e: PointerEvent<HTMLDivElement>) => {
    e.currentTarget.setPointerCapture(e.pointerId)
    setDrag({ x: e.clientX, w: width })
  }
  const onMove = (e: PointerEvent<HTMLDivElement>) => { if (drag) onWidth(drag.w + drag.x - e.clientX) }
  const onKey = (e: KeyboardEvent<HTMLDivElement>) => {
    const step = e.shiftKey ? 40 : 16
    if (e.key === 'ArrowLeft') onWidth(width + step)
    else if (e.key === 'ArrowRight') onWidth(width - step)
    else if (e.key === 'Home') onWidth(DOCK_MIN)
    else if (e.key === 'End') onWidth(DOCK_MAX)
    else return
    e.preventDefault()
  }
  return (
    <div role="separator" aria-orientation="vertical" aria-label="Resize chat" aria-valuemin={DOCK_MIN}
      aria-valuemax={DOCK_MAX} aria-valuenow={width} tabIndex={0}
      onPointerDown={onDown} onPointerMove={onMove} onPointerUp={() => setDrag(null)} onKeyDown={onKey}
      className={cn('group absolute inset-y-0 -left-1.5 z-10 hidden w-3 cursor-col-resize touch-none outline-none lg:block')}>
      <span aria-hidden="true" className={cn('absolute inset-y-0 left-1/2 w-px -translate-x-1/2 transition-colors',
        'group-hover:w-0.5 group-hover:bg-pine/40 group-focus-visible:w-0.5 group-focus-visible:bg-pine',
        drag && 'w-0.5 bg-pine/60')} />
    </div>
  )
}

/** The minimized docked chat: a bottom-right pill with the thread title; a dot when a reply came in meanwhile. */
export function ChatPill({ title, unread, onOpen }: { title: string; unread: boolean; onOpen: () => void }) {
  return (
    <button type="button" onClick={onOpen} aria-label={`Open chat: ${title}${unread ? ' (new reply)' : ''}`}
      className={cn('fixed right-5 bottom-5 z-30 hidden max-w-72 items-center gap-2.5 rounded-full border border-border',
        'bg-card py-2 pr-4 pl-3 text-sm text-ink shadow-[0_1px_2px_rgb(24_34_43/0.06),0_10px_28px_-10px_rgb(24_34_43/0.3)]',
        'transition-colors hover:border-input lg:flex animate-in fade-in-0 slide-in-from-bottom-2 duration-200', FOCUS)}>
      <span className="relative">
        <MessageCircle aria-hidden="true" className="size-4 text-pine" />
        {unread && <span aria-hidden="true" className="absolute -top-0.5 -right-0.5 size-2 rounded-full bg-pine ring-2 ring-card" />}
      </span>
      <span className="truncate">{title}</span>
    </button>
  )
}
