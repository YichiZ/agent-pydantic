import { useEffect, useRef, useState, useSyncExternalStore } from 'react'
import { flushSync } from 'react-dom'
import { getJson, useJson, useRun, useWaking, type Citation, type Job, type JobDetail, type Me, type Shown } from '../api.ts'
import { Chat } from './Chat.tsx'
import { onAddressChange, selectedId } from '../hash.ts'
import { WAKING } from '../labels.ts'
import { Menu } from '../Menu.tsx'
import { Referral } from '../Referral.tsx'
import { useSession } from '../session.ts'
import { ReferralList } from './ReferralList.tsx'
import { RunSteps, StartRun } from './Run.tsx'

const PHONE = '(width < 45em)' // as in index.css
const onPhoneChange = (notify: () => void) => {
  const query = window.matchMedia?.(PHONE)
  query?.addEventListener('change', notify)
  return () => query?.removeEventListener('change', notify)
}
const isPhone = () => window.matchMedia?.(PHONE).matches ?? false

/** What the reader chose to see, for the referral it was chosen on: `run` is that referral's start time, if known. */
type Choice = { id: string; run?: string | null; shown: Shown | null }

type Listed = { me?: Me; referrals: Job[] }

/** Without accounts, from the server on this machine. */
const listLocal = async (url: string, init: RequestInit): Promise<Listed> => ({ referrals: await getJson<Job[]>(url, init) })

/** Every referral. Signed in it can also run them and answer questions; the local viewer only shows them. */
export function Viewer() {
  const session = useSession()
  const api = session?.api
  const root = api ? '/api/referrals' : '/api/jobs'
  const id = useSyncExternalStore(onAddressChange, selectedId)
  const phone = useSyncExternalStore(onPhoneChange, isPhone)
  const runId = api && id?.startsWith('run-') ? id.slice('run-'.length) : null
  const [reloads, setReloads] = useState(0)
  const list = useJson<Listed>(root, reloads, api?.load ?? listLocal)
  const jobs = list.data?.referrals
  const published = useJson<JobDetail>(id && !runId ? `${root}/${id}` : null, reloads, api?.load)
  const run = useRun(runId, reloads, api?.load)
  const waking = useWaking(run.loading)
  const refresh = () => setReloads((count) => count + 1)
  const pane = useRef<HTMLElement>(null)
  const heading = useRef<HTMLHeadingElement>(null)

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

  // The focus moves to the referral that is opened, and back to its row.
  const opened = useRef<string>(undefined)
  useEffect(() => {
    if (id) {
      if (!runId) opened.current = id // a run has no row, so it leads back to the referral it was started from
      return pane.current?.focus()
    }
    const row = opened.current && document.querySelector<HTMLElement>(`.jobs a[href="#${opened.current}"]`)
    if (row) row.focus()
    else if (api) heading.current?.focus() // the sign-in form had it and is gone
  }, [id, runId, api])

  const { error, loading } = runId ? run : published
  // One event's published result and its runs are the same referral, and only the first has a name from the start.
  const sibling = runId ? jobs?.find(({ event_id }) => event_id === run.data?.event_id) : undefined
  const job = runId ? run.data && { ...run.data, title: run.data.title ?? sibling?.title ?? null } : published.data
  const current = choice && job && (choice.run === undefined || choice.run === job.started_at) ? choice.shown : null

  const openCitation = (hash: string, citation: Citation | null) => {
    location.hash = hash
    setChoice({ id: hash, shown: citation && { page: citation.page, cite: citation } })
    if (chatOpen) toggleChat(false, pane)
  }

  const leave = () => {
    if (question.current?.value.trim() && !window.confirm("You have a question that you haven't sent. Sign out and lose it?")) return
    session?.signOut()
  }

  // A run that ended without a result can be tried again from its own page.
  const canRun = !runId || ['failed', 'cancelled'].includes(job?.status ?? '')
  const nothingToPick = !api && !id && !list.loading && !jobs?.length
  return (
    <>
      {api && <Menu at="viewer" me={list.data?.me} covered={phone && chatOpen} onSignOut={leave} />}
      <div
        className={api ? 'app hosted' : 'app'}
        data-view={id ? 'referral' : nothingToPick ? 'list-only' : 'list'}
        onKeyDown={(event) => {
          if (event.key === 'Escape' && chatOpen) toggleChat(false, opener)
        }}
      >
        <main className="parts">
          <ReferralList
            heading={heading}
            jobs={jobs}
            local={!api}
            error={list.error}
            loading={list.loading || published.loading}
            selected={id}
            covered={phone && chatOpen}
            onRefresh={refresh}
          />
          <section className="pane" ref={pane} tabIndex={-1} aria-label="Referral" inert={phone && chatOpen}>
            {id && (
              <div className="back">
                <h1 className="hidden">Referral</h1>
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
                loadImage={api?.loadImage}
                onShow={(shown) => setChoice({ id, run: job.started_at, shown })}
              >
                {runId && run.data && (
                  <RunSteps run={run.data} reconnecting={run.reconnecting} publishedId={sibling?.id} />
                )}
                {api && canRun && (
                  <StartRun
                    onStart={() => api.post<{ id: string }>('/api/runs', { event_id: job.event_id })}
                    onStarted={(started) => {
                      location.hash = `run-${started}`
                      pane.current?.focus()
                    }}
                  />
                )}
              </Referral>
            ) : (
              !error && (
                <p className="placeholder" role="status">
                  {run.reconnecting
                    ? run.reconnecting
                    : waking
                      ? WAKING
                      : id
                        ? 'Loading referral'
                        : 'Choose a referral to see its pages and outcome.'}
                </p>
              )
            )}
          </section>
        </main>
        {api && (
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
                onAsk={(body, signal) => api.post('/api/chat', body, { signal })}
                onCite={openCitation}
              />
            </aside>
          </>
        )}
      </div>
    </>
  )
}
