import { useEffect, useRef, type RefObject } from 'react'
import type { Person } from '../api.ts'
import { capitalized, nameOf, receivedAt, sourceOf, WAKING } from '../labels.ts'
import type { Task, TaskList } from './api.ts'
import { dayOf, decidedLine, heldFor, isDue, isMine, tabOf, TABS, type Tab } from './labels.ts'

const EMPTY: Record<Tab, string> = {
  todo: 'Nothing to do. Every referral is decided, waiting or with you.',
  mine: "You haven't taken a referral. Take one under To do.",
  waiting: "No referral is waiting for a doctor's office.",
  done: 'Nothing is approved or rejected yet.',
}

const followUpOf = (task: Task) => task.review?.follow_up_on ?? ''

type Props = {
  heading: RefObject<HTMLHeadingElement | null>
  list?: TaskList
  error?: string
  loading: boolean
  waking: boolean
  /** Announced, and shown under the heading. */
  said: string
  tab: Tab
  onTab: (tab: Tab) => void
  problem: { text: string } | null
  /** Referrals that have left the queue, with a note that was never saved. */
  leftNotes: { id: string; name: string }[]
  /** What was entered but not saved, as a tag. */
  unsaved: (task: Task) => string | null
  isSending: (task: Task) => boolean
  onTake: (task: Task) => Promise<void>
  onRefresh: () => void
}

export function QueueList(props: Props) {
  const { heading, list, error, loading, waking, said, tab, onTab, problem, leftNotes, unsaved, isSending, onTake, onRefresh } = props
  const alert = useRef<HTMLParagraphElement>(null)
  useEffect(() => {
    if (problem) alert.current?.focus() // the button that was pressed may be gone
  }, [problem])

  // A refresh can remove the button or row that has the focus. React reports no blur then, so it is still known here.
  const focused = useRef<string | null>(null)
  const nav = useRef<HTMLElement>(null)
  useEffect(() => {
    if (!focused.current || document.activeElement !== document.body) return
    const link = nav.current?.querySelector<HTMLElement>(`a[href="#${CSS.escape(focused.current)}"]`)
    ;(link ?? heading.current)?.focus()
  }, [list, heading])

  const tasksIn = (each: Tab) => list?.tasks.filter((task) => tabOf(task, list.me) === each) ?? []
  const tasks = tasksIn(tab)
  if (tab === 'waiting') tasks.sort((a, b) => followUpOf(a).localeCompare(followUpOf(b))) // tasksIn made this array
  return (
    <nav className="list" aria-label="Work queue" ref={nav}>
      <header>
        <h1 ref={heading} tabIndex={-1}>
          Work queue
        </h1>
        <button type="button" className="plain" onClick={onRefresh} aria-busy={loading}>
          Refresh
        </button>
      </header>
      <p className="note">Referrals that need a decision from you.</p>
      {error && (
        <p className="alert" role="alert">
          {error}
        </p>
      )}
      {problem && (
        <p className="alert" role="alert" ref={alert} tabIndex={-1}>
          {problem.text}
        </p>
      )}
      <p className="note" role="status">
        {!list && !error ? (waking ? WAKING : 'Loading the queue') : said}
      </p>
      {list && (
        <>
          <div className="tabs" role="group" aria-label="Choose a list">
            {(Object.keys(TABS) as Tab[]).map((each) => (
              <button key={each} type="button" className="plain" aria-pressed={each === tab} onClick={() => onTab(each)}>
                {TABS[each]} <b>{tasksIn(each).length}</b>
              </button>
            ))}
          </div>
          {tasks.length === 0 && <p className="note">{EMPTY[tab]}</p>}
          <ol
            className="jobs"
            aria-label={TABS[tab]}
            onBlur={() => {
              focused.current = null
            }}
          >
            {tasks.map((task) => (
              <li
                key={task.id}
                onFocus={() => {
                  focused.current = task.id
                }}
              >
                <Row task={task} me={list.me} unsaved={unsaved(task)} />
                {task.state === 'todo' && (
                  <button
                    type="button"
                    className="plain"
                    aria-label={`Take ${nameOf(task)}`}
                    aria-disabled={isSending(task)}
                    onClick={(event) => event.detail < 2 && void onTake(task)}
                  >
                    Take
                  </button>
                )}
              </li>
            ))}
          </ol>
          {leftNotes.length > 0 && (
            <section className="left" aria-labelledby="left">
              <h2 id="left">Notes not saved</h2>
              <p className="meta">These referrals have left the queue. Open one to copy or discard its note.</p>
              <ul>
                {leftNotes.map(({ id, name }) => (
                  <li key={id}>
                    <a href={`#${id}`}>{name}</a>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}
    </nav>
  )
}

function Row({ task, me, unsaved }: { task: Task; me: Person; unsaved: string | null }) {
  const { review } = task
  return (
    <a href={`#${task.id}`}>
      <span className="what">
        <span className="name">{nameOf(task)}</span> {task.maybe_urgent && <span className="tag urgent">Maybe urgent</span>}{' '}
        {isDue(task) && <span className="tag needs_review">Follow-up due</span>}{' '}
        {unsaved && <span className="tag needs_review">{unsaved}</span>}
      </span>{' '}
      <span className="reason">{task.action && capitalized(task.action)}</span>{' '}
      <span className="meta">
        {sourceOf(task)}, {receivedAt(task.received_at)}
      </span>{' '}
      {task.state === 'taken' && review && (
        <span className="meta held">
          <span className="hidden">Held by </span>
          {isMine(task, me) ? 'You' : review.by.name}, {heldFor(review.taken_at)}
        </span>
      )}
      {task.state === 'waiting' && review?.follow_up_on && (
        <span className="meta held">
          Follow up {dayOf(review.follow_up_on)}, marked by {review.by.id === me.id ? 'you' : review.by.name}
        </span>
      )}
      {task.state === 'done' && review && <span className="meta held">{decidedLine(review, me)}</span>}
    </a>
  )
}
