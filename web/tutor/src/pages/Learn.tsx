import { useCallback, useEffect, useRef, useState } from 'react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Check, ChevronLeft, History } from 'lucide-react'
import { AnswerHistory } from '@/components/AnswerHistory'
import { ChatPane } from '@/components/ChatPane'
import { LearnActions, Mastered } from '@/components/LearnActions'
import { RoundBar } from '@/components/RoundBar'
import { RoundReview } from '@/components/RoundReview'
import { COLUMN } from '@/components/TurnActions'
import { PageTitle } from '@/components/shell/Page'
import { SkillMap } from '@/components/SkillMap'
import { Button } from '@/components/ui/button'
import type { Project } from '@/lib/chats'
import {
  chapterKey, chapterTitle, getLearnChat, groupChapters, isMastered, listChapters, nextChapter, percent, phaseLabel,
  progress, round, ROUND, START_TEXT, startLearn, suggestChapter, type Chapter, type Goal, type LearnChat,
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

/** Learn (design doc §3.7): the project's chapters with progress, and one chapter's session beside them. Below lg,
 * one at a time: the list, or the session with a way back. */
export function Learn({ sb, project, userId, email, usage, chatId, onTurnDone }: Props) {
  const [chapters, setChapters] = useState<Chapter[] | null>(null)
  const [listError, setListError] = useState('')
  const [picked, setPicked] = useState<Chapter | null>(null)  // a chapter with no session yet, before Start
  const [chat, setChat] = useState<LearnChat | null>(null)
  const [chatError, setChatError] = useState('')
  const [starting, setStarting] = useState(false)
  const [startError, setStartError] = useState('')
  const [opened, setOpened] = useState<{ chat: string; round: number } | null>(null)  // a review picked by hand
  const [historyOf, setHistoryOf] = useState<string | null>(null)  // the session whose answers are shown
  const [closed, setClosed] = useState('')  // the just-finished round whose review was closed, as `${chat}:${round}`
  const [reviewError, setReviewError] = useState('')
  const writing = useRef('')  // the review asked for, so it is asked for once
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
  const open = chatId ? (chat?.id === chatId ? chat : null) : null
  const selected = chatId !== null || picked !== null

  function openChapter(c: Chapter | null) {
    setStartError('')
    setPicked(c?.session ? null : c)
    navigate(learnPath(c?.session?.chat_id ?? null))
  }

  async function start(goal: Goal) {
    if (starting) return
    setStarting(true)
    setStartError('')
    let id = chatId
    try {
      if (!id) {
        if (!current) throw new Error('no chapter is picked')
        id = await startLearn(sb, current.source_id, current.chapter, goal)
      }
      const out = await sendMessage({ chatId: id, projectId: project.id, userId, text: START_TEXT, via: 'starter' }, { sb })
      if (out.learn) setChat({ id, title: chat?.title ?? '', view: out.learn, answers: [] })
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

  const view = open?.view ?? null
  const finished = view ? view.rounds.length - 1 : 0
  const showing = !view || !finished ? null
    : opened?.chat === chatId ? opened.round
      : round(view).justFinished && closed !== `${chatId}:${finished}` ? finished : null
  const unwritten = showing !== null && showing === finished && !view?.reviews.some((r) => r.round === showing)

  const writeReview = useCallback(async (id: string, key: string) => {
    if (writing.current === key) return
    writing.current = key
    setReviewError('')
    try {
      await sendMessage({ chatId: id, projectId: project.id, userId, button: 'round_review', via: 'button' }, { sb })
      await loadChat(id)
      void loadChapters()
    } catch (e) {
      writing.current = ''
      if (route.current === id) setReviewError((e as Error).message)
    }
  }, [sb, project.id, userId, loadChat, loadChapters])
  useEffect(() => {
    if (chatId && unwritten && !reviewError) void writeReview(chatId, `${chatId}:${finished}`)
  }, [chatId, unwritten, finished, reviewError, writeReview])

  function closeReview() {
    setOpened(null)
    setReviewError('')
    setClosed(`${chatId}:${finished}`)
  }

  const history = !!open?.answers.length && historyOf === chatId
  const title = current ? chapterTitle(current) : open?.title ?? ''
  const next = current && chapters ? nextChapter(chapters, current) : null
  let body: React.ReactNode
  let startShown = false  // the Start panel has its own big title: the bar is only for Back, below lg
  if (!selected) body = <Suggestion chapters={chapters} onOpen={openChapter} />
  else if (chatId && chatError) body = <p role="alert" className="p-6 text-sm text-destructive">{chatError}</p>
  else if (chatId && !open) body = <p className="p-6 text-sm text-graphite">Loading…</p>
  else if (chatId && !view) body = <p className="p-6 text-sm text-graphite">This chat isn't a Learn session.</p>
  else if (!view || view.next_action === 'start') {
    startShown = true
    body = <Start title={title} source={current?.chapter ? current.source : null} goal={view?.goal_level ?? null}
      busy={starting} error={startError} onStart={(g) => void start(g)} />
  } else {
    const over = history ? <AnswerHistory rounds={open!.answers} onClose={() => setHistoryOf(null)} />
      : chatId && showing !== null ? <RoundReview view={view} number={showing} error={reviewError}
        onRetry={() => setReviewError('')} onPick={(n) => setOpened({ chat: chatId, round: n })} onClose={closeReview} />
        : null
    // The conversation stays mounted under them: a half-typed answer or a reply on its way isn't lost.
    body = <>{over}<div className={cn('flex min-h-0 flex-1 flex-col', over && 'hidden')}>
      <RoundBar view={view} onReview={(n) => { if (chatId) setOpened({ chat: chatId, round: n }) }} />
      <SkillMap view={view} className="hidden border-b md:block" />
      <ChatPane key={chatId} sb={sb} projectId={project.id} userId={userId} chatId={chatId} email={email}
        allowance={usage?.messages} placeholder="Type your answer…"
        onChatCreated={() => {}} onTurnDone={() => { if (chatId) void loadChat(chatId); void loadChapters(); onTurnDone() }}
        actions={(send) => <LearnActions view={view} onSend={send} />}
        instead={(send) => view.next_action === 'review'
          ? <Mastered onSend={send} next={next ? () => openChapter(next) : null} /> : null}
        aboveInput={<SkillMap view={view} open={false} className="mb-3 border-y md:hidden" />} />
    </div></>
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
            {!!open?.answers.length && !history && (
              <button type="button" onClick={() => setHistoryOf(chatId)}
                className={cn('flex h-9 shrink-0 items-center gap-1.5 rounded-lg px-2 text-sm text-graphite hover:bg-ink/[0.05] hover:text-ink pointer-coarse:h-10 -mr-2', FOCUS)}>
                <History aria-hidden="true" className="size-4" />Your answers</button>
            )}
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
        Pick a chapter. The tutor asks questions until every part of it is solid.</p>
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
  const s = c.session
  const p = s ? progress(s.subskills, s.goal_level) : 0
  const status = !s ? 'not started' : isMastered(c) ? 'mastered' : `${percent(p)} to goal`
  return (
    <button type="button" onClick={onOpen} aria-current={current || undefined} aria-label={`${chapterTitle(c)}, ${status}`}
      title={chapterTitle(c)}
      className={cn('-mx-2 flex w-[calc(100%+1rem)] items-start gap-3 rounded-lg px-2 py-2 pointer-coarse:py-2.5',
        'text-left transition-colors hover:bg-ink/[0.035] aria-current:bg-pine/[0.07]', FOCUS)}>
      <span className={cn('line-clamp-2 min-w-0 flex-1 text-sm leading-5 text-ink', current && 'font-medium')}>{chapterTitle(c)}</span>
      {s && (
        <span aria-hidden="true" className="shrink-0 text-right text-xs leading-4 text-graphite tabular-nums">
          {isMastered(c) ? <span className="flex h-5 items-center gap-1 text-pine"><Check className="size-3.5" />{s.goal_level}/5</span> : <>
            {percent(p)}
            <span className="block h-1 w-8 overflow-hidden rounded-full bg-ink/[0.09]">
              <span className="block h-full rounded-full bg-pine" style={{ width: percent(p) }} />
            </span>
          </>}
        </span>
      )}
    </button>
  )
}

const GOALS: { level: Goal; name: string; detail: string }[] = [
  { level: 4, name: 'Solid', detail: 'You can do each part on your own (4/5).' },
  { level: 5, name: 'Full mastery', detail: 'You can teach each part, edge cases included (5/5).' },
]

/** A chapter's first open: pick a goal, then Start. `goal` set: the session exists (started over), its goal is kept. */
function Start({ title, source, goal, busy, error, onStart }: {
  title: string; source: string | null; goal: Goal | null; busy: boolean; error: string; onStart: (goal: Goal) => void
}) {
  const [pick, setPick] = useState<Goal>(goal ?? 4)
  return (
    <div className="flex-1 overflow-y-auto">
      <div className="mx-auto flex w-full max-w-xl flex-col px-4 py-10 sm:px-8 sm:py-16">
        {source && <p className="text-sm text-graphite">{source}</p>}
        <h3 className="font-serif text-[1.75rem] leading-tight font-medium text-ink sm:text-[2rem]">{title}</h3>
        <p className="mt-3 text-[15px] leading-relaxed text-graphite">
          Rounds of {ROUND} questions, one at a time. The first round finds your gaps; the next ones close them. Miss a
          question and you get a second, easier try. After each round you see your score and the real answers.</p>
        {goal === null ? (
          <fieldset className="mt-8">
            <legend className="text-sm font-medium text-ink">Your goal</legend>
            <div className="mt-3 grid gap-2.5 sm:grid-cols-2">
              {GOALS.map((g) => (
                <label key={g.level} className={cn('flex cursor-pointer gap-3 rounded-xl border bg-card p-3.5 transition-colors',
                  'has-checked:border-pine has-checked:bg-pine/[0.04] has-focus-visible:ring-2 has-focus-visible:ring-ring',
                  'hover:border-pine/40')}>
                  <input type="radio" name="goal" value={g.level} checked={pick === g.level} onChange={() => setPick(g.level)}
                    className="mt-1 accent-pine" />
                  <span>
                    <span className="block text-sm font-medium text-ink">{g.name}</span>
                    <span className="mt-0.5 block text-[13px] leading-snug text-graphite">{g.detail}</span>
                  </span>
                </label>
              ))}
            </div>
          </fieldset>
        ) : <p className="mt-6 text-sm text-graphite">
          Goal: <span className="text-ink">{GOALS.find((g) => g.level === goal)?.name} ({goal}/5)</span></p>}
        <div className="mt-8 flex flex-wrap items-center gap-3">
          <Button type="button" size="lg" className="px-5" disabled={busy} onClick={() => onStart(goal ?? pick)}>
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
  const s = c?.session
  const done = s ? percent(progress(s.subskills, s.goal_level)) : ''
  return (
    <div className="flex-1 overflow-y-auto">
      <div className="mx-auto w-full max-w-xl px-8 py-16">
        {!c ? <p className="text-sm text-graphite">
          {chapters.length ? 'Every chapter is mastered. Pick one to review it.' : 'Chapters you add will open here.'}</p> : <>
          <p className="text-sm text-graphite">{s ? 'Pick up where you stopped' : 'A good place to start'}</p>
          <h2 className="mt-1 font-serif text-[2rem] leading-tight font-medium text-balance text-ink">{chapterTitle(c)}</h2>
          {c.chapter && <p className="mt-2 text-sm text-graphite">{c.source}</p>}
          {s ? (
            <div className="mt-7 max-w-sm">
              <p className="flex items-baseline justify-between gap-4 text-sm text-graphite">
                {phaseLabel(s.phase)}<span className="tabular-nums">{done} to goal</span></p>
              <span aria-hidden="true" className="mt-2 block h-1.5 overflow-hidden rounded-full bg-ink/[0.09]">
                <span className="block h-full rounded-full bg-pine" style={{ width: done }} />
              </span>
            </div>
          ) : <p className="mt-3 text-[15px] leading-relaxed text-graphite">
            {ROUND} questions find your gaps, then the next rounds close them.</p>}
          <Button type="button" size="lg" className="mt-8 px-5" onClick={() => onOpen(c)}>{s ? 'Continue' : 'Start chapter'}</Button>
        </>}
      </div>
    </div>
  )
}
