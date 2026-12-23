import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { flushSync } from 'react-dom'
import { apiUrl, useJson, useRun, useWaking, type Citation, type Job, type JobDetail, type Shown } from './api.ts'
import { Chat } from './Chat.tsx'
import { WAKING } from './labels.ts'
import { Referral } from './Referral.tsx'
import { ReferralList } from './ReferralList.tsx'
import { RunSteps, StartRun } from './Run.tsx'

const onHashChange = (notify: () => void) => {
  window.addEventListener('hashchange', notify)
  return () => window.removeEventListener('hashchange', notify)
}
// Only id characters, so a crafted hash can't point the request at another path.
const selectedId = () => /^#([\w-]+)$/.exec(location.hash)?.[1] ?? null

const PHONE = '(max-width: 719px)'
const onPhoneChange = (notify: () => void) => {
  const query = window.matchMedia?.(PHONE)
  query?.addEventListener('change', notify)
  return () => query?.removeEventListener('change', notify)
}
const isPhone = () => window.matchMedia?.(PHONE).matches ?? false

/** What the reader chose to see, for the referral it was chosen on: `run` is that referral's start time, if known. */
type Choice = { id: string; run?: string | null; shown: Shown | null }

export function App() {
  const id = useSyncExternalStore(onHashChange, selectedId)
  const phone = useSyncExternalStore(onPhoneChange, isPhone)
  const hosted = apiUrl() !== null
  const runId = hosted && id?.startsWith('run-') ? id.slice('run-'.length) : null
  const [reloads, setReloads] = useState(0)
  const list = useJson<Job[]>('/api/jobs', reloads)
  const published = useJson<JobDetail>(id && !runId ? `/api/jobs/${id}` : null, reloads)
  const run = useRun(runId, reloads)
  const waking = useWaking(run.loading)
  const refresh = () => setReloads((count) => count + 1)
  const main = useRef<HTMLElement>(null)

  const [choice, setChoice] = useState<Choice | null>(null)
  if (choice && choice.id !== id) setChoice(null) // the reader left it, so coming back starts afresh

  const [chatOpen, setChatOpen] = useState(false) // only a narrow screen hides it
  const opener = useRef<HTMLButtonElement>(null)
  const question = useRef<HTMLTextAreaElement>(null)
  // Rendered before the focus moves, because what is hidden can't take it.
  const toggleChat = (open: boolean, focus: { current: HTMLElement | null }) => {
    flushSync(() => setChatOpen(open))
    focus.current?.focus()
  }

  // On a narrow screen the list gives way to the referral, so the focus has to move with it.
  useEffect(() => {
    if (id && window.matchMedia?.('(max-width: 1099px)').matches) main.current?.focus()
  }, [id])

  const { error, loading } = runId ? run : published
  // One event's published result and its runs are the same referral, and only the first has a name from the start.
  const sibling = runId ? list.data?.find(({ event_id }) => event_id === run.data?.event_id) : undefined
  const job = runId ? run.data && { ...run.data, title: run.data.title ?? sibling?.title ?? null } : published.data
  const current = choice && job && (choice.run === undefined || choice.run === job.started_at) ? choice.shown : null

  const openCitation = (hash: string, citation: Citation | null) => {
    location.hash = hash
    setChoice({ id: hash, shown: citation && { page: citation.page, cite: citation } })
    if (chatOpen) toggleChat(false, main)
  }

  const nothingToPick = !hosted && !id && !list.loading && !list.data?.length
  return (
    <div
      className={hosted ? 'app hosted' : 'app'}
      data-view={id ? 'referral' : nothingToPick ? 'list-only' : 'list'}
      onKeyDown={(event) => {
        if (event.key === 'Escape' && chatOpen) toggleChat(false, opener)
      }}
    >
      <ReferralList
        jobs={list.data}
        error={list.error}
        loading={list.loading || published.loading}
        selected={id}
        covered={phone && chatOpen}
        onRefresh={refresh}
      />
      <main ref={main} tabIndex={-1} aria-label="Referral" inert={phone && chatOpen}>
        {id && (
          <div className="back">
            <a href="#">All referrals</a>
            <button type="button" className="plain" onClick={refresh} aria-busy={loading}>
              Refresh
            </button>
          </div>
        )}
        {error && (
          <p className="alert" role="alert">
            {error}
          </p>
        )}
        {id && job ? (
          <Referral
            // A run keeps its key as it starts, so that its steps are announced as changes.
            key={runId ? id : `${id} ${job.started_at}`}
            job={job}
            shown={current}
            onShow={(shown) => setChoice({ id, run: job.started_at, shown })}
          >
            {runId && run.data && (
              <RunSteps run={run.data} reconnecting={run.reconnecting ?? false} publishedId={sibling?.id} />
            )}
            {hosted && !runId && (
              <StartRun
                eventId={job.event_id}
                onStarted={(started) => {
                  location.hash = `run-${started}`
                  main.current?.focus()
                }}
              />
            )}
          </Referral>
        ) : (
          !error && (
            <p className="placeholder" role="status">
              {run.reconnecting
                ? "Can't reach the server. Reconnecting."
                : waking
                  ? WAKING
                  : id
                    ? 'Loading referral'
                    : 'Choose a referral to see its pages and outcome.'}
            </p>
          )
        )}
      </main>
      {hosted && (
        <>
          <button
            type="button"
            className="primary opener"
            ref={opener}
            hidden={chatOpen}
            aria-expanded={chatOpen}
            aria-controls="chat"
            onClick={() => toggleChat(true, question)}
          >
            Ask about referrals
          </button>
          <aside id="chat" className={chatOpen ? 'chat open' : 'chat'} aria-labelledby="chat-title">
            <header>
              <h2 id="chat-title">Ask about referrals</h2>
              <button type="button" className="plain close" onClick={() => toggleChat(false, opener)}>
                Close
              </button>
            </header>
            <p className="meta">
              Answers can be wrong. Questions go to OpenAI and are kept in our logs and database for at least 30 days.
              Don't enter patient details.
            </p>
            <Chat
              open={id && !(error && !job) ? { id: runId ?? id, isRun: runId !== null } : null}
              active={current?.cite}
              box={question}
              onCite={openCitation}
            />
          </aside>
        </>
      )}
    </div>
  )
}
