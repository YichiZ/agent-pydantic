import { useCallback, useEffect, useRef, useState } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { ChevronLeft } from 'lucide-react'
import { ChatPane } from '@/components/ChatPane'
import { StartOver } from '@/components/StartOver'
import { COLUMN } from '@/components/TurnActions'
import { PageTitle } from '@/components/shell/Page'
import { Button } from '@/components/ui/button'
import type { Project } from '@/lib/chats'
import {
  chapterKey, chapterTitle, getLearnChat, groupChapters, listChapters, START_TEXT, startLearn, suggestChapter,
  type Chapter, type LearnChat,
} from '@/lib/learn'
import type { Usage } from '@/lib/limits'
import { learnPath, navigate } from '@/lib/route'
import { sendMessage } from '@/lib/send'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

type Props = {
  sb: SupabaseClient; project: Project; userId: string; email: string; usage: Usage | null
  /** The open session, from `/app/learn/:chatId`. */
  chatId: string | null
  /** A turn finished: the message allowance changed. */
  onTurnDone: () => void
}

/** Learn: the project's chapters, and one chapter's tutoring session beside them. Below lg, one at a time: the list,
 * or the session with a way back. */
export function Learn({ sb, project, userId, email, usage, chatId, onTurnDone }: Props) {
  const [chapters, setChapters] = useState<Chapter[] | null>(null)
  const [listError, setListError] = useState('')
  const [picked, setPicked] = useState<Chapter | null>(null)  // a chapter with no session yet, before Start
  const [chat, setChat] = useState<LearnChat | null>(null)
  const [chatError, setChatError] = useState('')
  const [starting, setStarting] = useState(false)
  const [startError, setStartError] = useState('')
  const route = useRef(chatId)
  useEffect(() => { route.current = chatId }, [chatId])

  const loadChapters = useCallback(async () => {
    try {
      setChapters(await listChapters(sb, project.id))
      setListError('')
    } catch (e) {
      setListError((e as Error).message)
    }
  }, [sb, project.id])
  useEffect(() => { void loadChapters() }, [loadChapters])

  /** Reads the session; applied only if it is still the one open. */
  const loadChat = useCallback(async (id: string) => {
    try {
      const c = await getLearnChat(sb, id)
      if (route.current === id) { setChat(c); setChatError('') }
    } catch (e) {
      if (route.current === id) setChatError((e as Error).message)
    }
  }, [sb])
  useEffect(() => { if (chatId) void loadChat(chatId) }, [chatId, loadChat])

  const current = chatId ? chapters?.find((c) => c.session?.chat_id === chatId) ?? null : picked
  const open = chatId && chat?.id === chatId ? chat : null
  const selected = chatId !== null || picked !== null

  function openChapter(c: Chapter | null) {
    setStartError('')
    setPicked(c?.session ? null : c)
    navigate(learnPath(c?.session?.chat_id ?? null))
  }

  async function start() {
    if (starting) return
    setStarting(true)
    setStartError('')
    let id = chatId
    try {
      if (!id) {
        if (!current) throw new Error('no chapter is picked')
        id = await startLearn(sb, current.source_id, current.chapter)
      }
      await sendMessage({ chatId: id, projectId: project.id, userId, text: START_TEXT, via: 'starter' }, { sb })
    } catch (e) {
      setStartError(`The tutor didn't start: ${(e as Error).message}`)
    }
    setStarting(false)
    if (!id) return
    setPicked(null)
    navigate(learnPath(id))
    void loadChat(id)
    void loadChapters()
    onTurnDone()
  }

  async function startOver(id: string) {
    await sendMessage({ chatId: id, projectId: project.id, userId, button: 'start_over', via: 'button' }, { sb })
    await loadChat(id)
  }

  const title = current ? chapterTitle(current) : open?.title ?? ''
  const running = open?.isLearn === true && open.started
  let body: React.ReactNode
  let startShown = false  // the Start panel has its own big title: the bar is only for Back, below lg
  if (!selected) body = <Suggestion chapters={chapters} onOpen={openChapter} />
  else if (chatId && chatError) body = <p role="alert" className="p-6 text-sm text-destructive">{chatError}</p>
  else if (chatId && !open) body = <p className="p-6 text-sm text-graphite">Loading…</p>
  else if (open && !open.isLearn) body = <p className="p-6 text-sm text-graphite">This chat isn't a Learn session.</p>
  else if (!running) {
    startShown = true
    body = <Start title={title} source={current?.chapter ? current.source : null} busy={starting} error={startError}
      onStart={() => void start()} />
  } else {
    body = <ChatPane key={chatId} sb={sb} projectId={project.id} userId={userId} chatId={chatId} email={email}
      allowance={usage?.messages} placeholder="Type your answer…" onChatCreated={() => {}}
      onTurnDone={() => { void loadChapters(); onTurnDone() }} />
  }

  return (
    <div className="flex h-full min-h-0">
      <div className={cn('w-full overflow-y-auto bg-paper lg:block lg:w-80 lg:shrink-0 lg:border-r', selected && 'hidden')}>
        <ChapterList chapters={chapters} error={listError} selected={current} onOpen={openChapter} />
      </div>
      <section aria-label="Session" className={cn('@container min-w-0 flex-1 flex-col bg-card', selected ? 'flex' : 'hidden lg:flex')}>
        {selected && (
          <header className={cn('shrink-0 border-b', startShown && 'lg:hidden')}>
            <div className={cn(COLUMN, 'flex h-12 items-center gap-1')}>
            <button type="button" onClick={() => openChapter(null)} aria-label="Back to chapters"
              className={cn('-ml-2.5 grid size-10 shrink-0 place-items-center rounded-lg text-graphite hover:bg-ink/[0.05] hover:text-ink lg:hidden', FOCUS)}>
              <ChevronLeft className="size-[18px]" /></button>
            <h2 className="min-w-0 flex-1 truncate px-1 font-serif text-[1.15rem] font-medium text-ink lg:px-0" title={title}>{title}</h2>
            {running && chatId && <StartOver onConfirm={() => startOver(chatId)} />}
            </div>
          </header>
        )}
        {body}
      </section>
    </div>
  )
}

function ChapterList({ chapters, error, selected, onOpen }: {
  chapters: Chapter[] | null; error: string; selected: Chapter | null; onOpen: (c: Chapter) => void
}) {
  const groups = groupChapters(chapters ?? [])
  return (
    <div className="px-4 pt-7 pb-12 sm:px-8 sm:pt-12 lg:px-5">
      <PageTitle tag="Beta">Learn</PageTitle>
      <p className="mt-2 text-sm leading-relaxed text-graphite">
        Pick a chapter. The tutor reads it, then teaches it by asking you questions.</p>
      {error && <p role="alert" className="mt-4 text-sm text-destructive">{error}</p>}
      {chapters === null && !error && <p className="mt-8 text-sm text-graphite">Loading…</p>}
      {chapters?.length === 0 && <p className="mt-8 text-sm text-graphite">No chapters yet. Add a PDF or a link in the Knowledge Base.</p>}
      <div className="mt-7 flex flex-col gap-8">
        {groups.map((g) => {
          const id = `chapters-${g.title.replace(/\W+/g, '-').toLowerCase()}`
          return (
            <section key={g.title} aria-labelledby={id}>
              <h2 id={id} className="font-serif text-[1.05rem] leading-snug font-medium text-ink wrap-anywhere">{g.title.replace(/\.pdf$/i, '')}</h2>
              <ul className="mt-1.5">
                {g.rows.map((c) => (
                  <li key={chapterKey(c)}>
                    <ChapterRow chapter={c} current={selected !== null && chapterKey(selected) === chapterKey(c)} onOpen={() => onOpen(c)} />
                  </li>
                ))}
              </ul>
            </section>
          )
        })}
      </div>
    </div>
  )
}

function ChapterRow({ chapter: c, current, onOpen }: { chapter: Chapter; current: boolean; onOpen: () => void }) {
  return (
    <button type="button" onClick={onOpen} aria-current={current || undefined}
      aria-label={`${chapterTitle(c)}, ${c.session ? 'started' : 'not started'}`} title={chapterTitle(c)}
      className={cn('-mx-2 flex w-[calc(100%+1rem)] items-start gap-3 rounded-lg px-2 py-2 pointer-coarse:py-2.5',
        'text-left transition-colors hover:bg-ink/[0.035] aria-current:bg-pine/[0.07]', FOCUS)}>
      <span className={cn('line-clamp-2 min-w-0 flex-1 text-sm leading-5 text-ink', current && 'font-medium')}>{chapterTitle(c)}</span>
      {c.session && <span aria-hidden="true" className="shrink-0 text-xs leading-5 text-pine">Started</span>}
    </button>
  )
}

/** A session with no messages yet: what will happen, then Start. */
function Start({ title, source, busy, error, onStart }: {
  title: string; source: string | null; busy: boolean; error: string; onStart: () => void
}) {
  return (
    <div className="flex-1 overflow-y-auto">
      <div className="mx-auto flex w-full max-w-xl flex-col px-4 py-10 sm:px-8 sm:py-16">
        {source && <p className="text-sm text-graphite">{source}</p>}
        <h3 className="font-serif text-[1.75rem] leading-tight font-medium text-ink sm:text-[2rem]">{title}</h3>
        <p className="mt-3 text-[15px] leading-relaxed text-graphite">
          The tutor asks a few questions to see what you know, draws a skill map, then teaches the rest by asking. Say
          “show progress”, “harder”, “easier” or “just tell me” whenever you like.</p>
        <div className="mt-8 flex flex-wrap items-center gap-3">
          <Button type="button" size="lg" className="px-5" disabled={busy} onClick={onStart}>
            {busy ? 'Starting…' : 'Start'}</Button>
          {busy && <span aria-live="polite" className="text-sm text-graphite">The first question can take up to a minute.</span>}
        </div>
        {error && <p role="alert" className="mt-4 text-sm text-destructive">{error}</p>}
      </div>
    </div>
  )
}

/** Beside the list with nothing open: the session to carry on with, else the first chapter to start. */
function Suggestion({ chapters, onOpen }: { chapters: Chapter[] | null; onOpen: (c: Chapter) => void }) {
  if (!chapters) return null  // loading, or an error the list already shows
  const c = suggestChapter(chapters)
  return (
    <div className="flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-xl px-8 py-16">
        {!c ? <p className="text-sm text-graphite">Chapters you add will open here.</p> : <>
          <p className="text-sm text-graphite">{c.session ? 'Pick up where you stopped' : 'A good place to start'}</p>
          <h2 className="mt-1 font-serif text-[2rem] leading-tight font-medium text-balance text-ink">{chapterTitle(c)}</h2>
          {c.chapter && <p className="mt-2 text-sm text-graphite">{c.source}</p>}
          <Button type="button" size="lg" className="mt-8 px-5" onClick={() => onOpen(c)}>{c.session ? 'Continue' : 'Start chapter'}</Button>
        </>}
      </div>
    </div>
  )
}
