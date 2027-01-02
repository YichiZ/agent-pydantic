import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { RequestError, useJson, useWaking, type Shown } from '../api.ts'
import { focusRow, onAddressChange, replaceAddress, selectedId } from '../hash.ts'
import { nameOf, WAKING } from '../labels.ts'
import { useLeaveWarning } from '../leave.ts'
import { Menu } from '../Menu.tsx'
import { SITE_NAME } from '../name.ts'
import { Referral } from '../Referral.tsx'
import { useStaff } from '../session.ts'
import { act as sendAction, type Action, type Task, type TaskDetail, type TaskList } from './api.ts'
import { draftFor, NO_DRAFT, type Draft } from './draft.ts'
import { isMine, TABS, type Tab } from './labels.ts'
import { QueueList } from './QueueList.tsx'
import { LeftNote, ReviewPanel } from './ReviewPanel.tsx'

const TITLE = `Work queue - ${SITE_NAME}`
const REFRESH_MS = 30_000
const STILL_HERE_MS = 5 * 60_000 // well inside the 30 minutes after which others can take a referral
const TIMES_OUT_MS = 29 * 60_000 // a little less, because the two clocks aren't the same

/** What an action led to. Null if there is nothing to tell: another one was still on its way, or the user has moved on. */
export type Outcome = { error?: string; conflict?: boolean } | null

/** The list that a link to this page asks for: `/queue/?list=mine`. */
const askedTab = (): Tab => {
  const list = new URLSearchParams(location.search).get('list') ?? ''
  return Object.hasOwn(TABS, list) ? (list as Tab) : 'todo'
}

const sameState = (a: Task, b: Task) =>
  a.run === b.run && a.state === b.state && a.review?.by.id === b.review?.by.id && a.review?.taken_at === b.review?.taken_at

type Props = {
  /** Half-entered, by user, then by referral. Kept outside, so that they survive signing in again. */
  allDrafts: Record<string, Record<string, Draft>>
  onDrafts: (change: (previous: Props['allDrafts']) => Props['allDrafts']) => void
}

export function Queue({ allDrafts, onDrafts }: Props) {
  const { userId, api, signOut } = useStaff()
  const drafts = allDrafts[userId] ?? {}
  const id = useSyncExternalStore(onAddressChange, selectedId)
  const [asked, setAsked] = useState({ list: 0, detail: 0, byHand: false })
  const list = useJson<TaskList>('/api/queue', asked.list, api.load)
  const detail = useJson<TaskDetail>(id && `/api/queue/${id}`, asked.detail, api.load)
  // What failed after the user had left the referral, or in the list. `at` is where they were then.
  const [problem, setProblem] = useState<{ at: string | null; text: string } | null>(null)
  const problemHere = problem?.at === id ? problem : null
  const refresh = (byHand: boolean) => {
    if (byHand) setProblem(null)
    setAsked(({ list, detail }) => ({ list: list + 1, detail: detail + 1, byHand }))
  }
  const reloadDetail = () => setAsked((previous) => ({ ...previous, detail: previous.detail + 1, byHand: false }))

  const tab = useSyncExternalStore(onAddressChange, askedTab)
  const chooseTab = (next: Tab) => replaceAddress(`?list=${next}${location.hash}`)
  const [choice, setChoice] = useState<{ id: string; run: string; shown: Shown } | null>(null)
  // Answers count only while the referral is held, because they are hidden after that.
  const hasAnswers = (task: Task) => {
    const { agent, followUp } = draftFor(drafts[task.id], task.run)
    return list.data && isMine(task, list.data.me) && (agent !== null || followUp !== undefined)
  }
  const hasNote = Object.values(drafts).some(({ note }) => note.trim())
  const unsaved = hasNote || Boolean(list.data?.tasks.some(hasAnswers))
  const pane = useRef<HTMLElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)

  // Quietly keeps the list fresh. Not the open referral: asking for that would keep a claim alive that nobody works on.
  useEffect(() => {
    if (list.loading) return
    const ask = () => {
      if (document.visibilityState === 'visible') setAsked((previous) => ({ ...previous, list: previous.list + 1, byHand: false }))
    }
    const timer = setTimeout(ask, REFRESH_MS)
    document.addEventListener('visibilitychange', ask)
    return () => {
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', ask)
    }
  }, [list.loading])

  const lastSign = useRef(0) // of its holder, to the server

  // The open referral follows the list.
  const listed = list.data?.tasks.find((task) => task.id === id)
  const followed = useRef(listed)
  useEffect(() => {
    if (listed === followed.current) return
    followed.current = listed
    const task = detail.data?.task
    if (!listed || !task || detail.loading || sameState(listed, task)) return
    const lost = listed.run === task.run && task.state === 'taken' && task.review?.by.id === userId && listed.state === 'todo'
    // Lost any sooner, a manager released it, and only the details say who.
    const timedOut = lost && Date.now() - lastSign.current >= TIMES_OUT_MS
    if (timedOut) detail.patch((previous) => ({ ...previous, task: listed }))
    else reloadDetail()
  }, [listed, detail, userId])

  // Work on the referral tells the server that its holder is still there, now and then.
  useEffect(() => {
    lastSign.current = Date.now()
  }, [detail.data])
  const stillHere = () => {
    const holding = list.data && detail.data && isMine(detail.data.task, list.data.me)
    if (!holding || Date.now() - lastSign.current < STILL_HERE_MS) return
    lastSign.current = Date.now()
    reloadDetail()
  }

  useLeaveWarning(unsaved)

  // The list and one referral are two pages, and the focus moves with them, back to the row that was open.
  const visits = useRef(0)
  const opened = useRef<string>(undefined)
  useEffect(() => {
    visits.current += 1
    if (id) {
      opened.current = id
      return pane.current?.focus()
    }
    if (!focusRow(opened.current)) heading.current?.focus() // the row may be in another list by now
  }, [id])
  const name = detail.data && nameOf(detail.data.task)
  useEffect(() => {
    document.title = name ? `${name} - ${TITLE}` : TITLE
    return () => {
      document.title = TITLE // signing out must not leave a patient's name in the tab
    }
  }, [name])

  // The referrals with an action on its way. The ref is for a second click before the next render.
  const busy = useRef<ReadonlySet<string>>(new Set())
  const [sending, setSending] = useState<ReadonlySet<string>>(new Set())
  const markSending = (ids: string[]) => {
    busy.current = new Set(ids)
    setSending(busy.current)
  }
  const act = async (task: Task, action: Action): Promise<Outcome> => {
    if (busy.current.has(task.id)) return null
    markSending([...busy.current, task.id])
    const visit = visits.current
    setProblem(null)
    try {
      const { task: next } = await sendAction(api, task, action)
      list.patch(({ me, tasks }) => ({ me, tasks: tasks.map((each) => (each.id === next.id ? next : each)) }))
      if (selectedId() === task.id) {
        // Never a new run's task on an old run's summary: the user would decide on something they haven't seen.
        detail.patch((previous) => (previous.task.run === next.run ? { ...previous, task: next } : previous))
      }
      refresh(false)
      return {}
    } catch (error) {
      const conflict = error instanceof RequestError && [404, 409].includes(error.status ?? 0)
      if (conflict) refresh(false)
      const text = error instanceof RequestError ? error.message : "The server's answer couldn't be read."
      if (visit === visits.current) return { error: text, conflict }
      setProblem({ at: selectedId(), text: `${nameOf(task)}: ${text}` })
      return null
    } finally {
      markSending([...busy.current].filter((each) => each !== task.id))
    }
  }

  const takeFromList = async (task: Task) => {
    const outcome = await act(task, { verb: 'take' })
    if (outcome?.error) setProblem({ at: null, text: outcome.error })
    if (!outcome || outcome.error || selectedId()) return // or the user has opened something else
    chooseTab('mine')
    location.hash = task.id
  }

  const setDraft = (draft: Draft, run?: string, name?: string) => {
    if (!id) return
    onDrafts((previous) => ({ ...previous, [userId]: { ...previous[userId], [id]: { ...draft, run, name } } }))
    if (draft !== NO_DRAFT) stillHere()
  }
  const leave = () => {
    if (unsaved && !window.confirm(`You have ${hasNote ? 'a note' : 'answers'} not saved yet. Sign out and lose ${hasNote ? 'it' : 'them'}?`)) return
    onDrafts((previous) => ({ ...previous, [userId]: {} }))
    signOut()
  }

  const hasLeft = (task: string) => list.data && !list.data.tasks.some((each) => each.id === task)
  const leftNotes = Object.entries(drafts).flatMap(([task, { note, name }]) =>
    note.trim() && hasLeft(task) ? [{ id: task, name: name ?? task }] : [],
  )
  const waking = useWaking((list.loading && !list.data) || sending.size > 0)
  const gone = Boolean(id && hasLeft(id) && detail.error) // what was loaded before may still be there
  const open = id && list.data && detail.data && !gone ? { ...detail.data, me: list.data.me } : null
  const shown = open && choice?.id === id && choice.run === open.task.run ? choice.shown : null
  return (
    <>
      <Menu at="queue" me={list.data?.me} onSignOut={leave} />
      <main className="app queue" data-view={id ? 'referral' : 'list-only'}>
        <QueueList
          heading={heading}
          list={list.data}
          error={list.error}
          loading={list.loading && (asked.byHand || !list.data)}
          waking={waking}
          said={asked.byHand ? (list.loading ? 'Refreshing' : list.error ? '' : 'Up to date') : ''}
          tab={tab}
          onTab={chooseTab}
          problem={id ? null : problemHere}
          leftNotes={leftNotes}
          unsaved={(task) => (drafts[task.id]?.note.trim() ? 'Unsaved note' : hasAnswers(task) ? 'Unsaved answers' : null)}
          isSending={(task) => sending.has(task.id)}
          onTake={takeFromList}
          onRefresh={() => refresh(true)}
        />
        <section className="pane" ref={pane} tabIndex={-1} aria-label="Referral">
          {id && (
            <div className="back">
              <h1 className="hidden">Referral</h1>
              <a href="#">Back to the queue</a>
              <button type="button" className="plain" onClick={() => refresh(true)} aria-busy={detail.loading}>
                Refresh referral
              </button>
            </div>
          )}
          {id && problemHere && (
            <p className="alert" role="alert">
              {problemHere.text}
            </p>
          )}
          {detail.error && (
            <p className="alert" role="alert">
              {detail.error}
            </p>
          )}
          {id && gone && drafts[id]?.note.trim() && (
            <LeftNote
              note={drafts[id].note}
              onDiscard={() => {
                setDraft(NO_DRAFT)
                pane.current?.focus()
              }}
            />
          )}
          {id && open ? (
            <Referral
              key={id}
              job={open.job}
              shown={shown}
              onShow={(next) => {
                setChoice({ id, run: open.task.run, shown: next })
                stillHere()
              }}
              loadImage={api.loadImage}
            >
              <ReviewPanel
                task={open.task}
                me={open.me}
                history={open.history}
                draft={draftFor(drafts[id], open.task.run)}
                onDraft={(draft) => setDraft(draft, open.task.run, nameOf(open.task))}
                sending={sending.has(open.task.id)}
                waking={waking}
                loading={detail.loading}
                byHand={asked.byHand}
                onAct={(action) => act(open.task, action)}
              />
            </Referral>
          ) : (
            !detail.error && (
              <p className="placeholder" role="status">
                {waking ? WAKING : 'Loading referral'}
              </p>
            )
          )}
        </section>
      </main>
    </>
  )
}
