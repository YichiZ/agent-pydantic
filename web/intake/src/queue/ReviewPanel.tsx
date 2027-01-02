import { useEffect, useId, useRef, useState } from 'react'
import type { Me, Person } from '../api.ts'
import { receivedAt, WAKING } from '../labels.ts'
import { AgentQuestion } from './AgentQuestion.tsx'
import type { Action, Decision, Review, Task } from './api.ts'
import { followUpDates, NO_DRAFT, type Draft } from './draft.ts'
import { agentLine, closedLine, dayOf, decidedLine, DECISIONS, heldFor, isDue, isMine } from './labels.ts'
import type { Outcome } from './Queue.tsx'

const MAX_NOTE = 1000
const DONE = {
  take: 'You have taken this referral.',
  release: 'Released. Anyone can take it now.',
  reopen: 'Reopened. Anyone can take it now.',
  decide: 'Your decision is recorded.',
}
const ASKED = 'Recorded. Now call or fax the office yourself.'

/** A field's name, or where an error that is about no field belongs. */
type Place = 'note' | 'agent' | 'wrong' | 'follow-up' | 'buttons' | 'panel'

type Props = {
  task: Task
  me: Me
  history: Review[]
  draft: Draft
  onDraft: (draft: Draft) => void
  sending: boolean
  waking: boolean
  /** The referral is being loaded again, by the user's own wish or not. */
  loading: boolean
  byHand: boolean
  onAct: (action: Action) => Promise<Outcome>
}

/** Who holds the referral, the decision, and what happened before. */
export function ReviewPanel({ task, me, history, draft, onDraft, sending, waking, loading, byHand, onAct }: Props) {
  const mine = isMine(task, me)
  const isManager = me.role === 'manager'
  const { review } = task
  const { note } = draft
  const [said, setSaid] = useState<{ text: string; about?: string } | null>(null)
  const [error, setError] = useState<{ at: Place; text: string; about?: string } | null>(null)
  const [target, setTarget] = useState<{ on: Place } | null>(null)
  const panel = useRef<HTMLElement>(null)
  const hint = useId()
  const dates = followUpDates()
  const followUp = draft.followUp ?? dates.suggested

  // What was said, or an error, goes when the state it is about does. A conflict is about the state that is still being loaded.
  const state = [task.run, task.state, review?.by.id, review?.taken_at].join(' ')
  if (error && ((loading && byHand) || (error.about && error.about !== state))) setError(null)
  else if (error && !error.about && !loading) setError({ ...error, about: state })
  if (said?.about && said.about !== state) setSaid(null)
  else if (said && !said.about && !loading) setSaid({ ...said, about: state })

  // After an action the button that was pressed may be gone, so the focus goes where the work continues.
  useEffect(() => {
    if (!target) return
    const field = panel.current?.querySelector<HTMLElement>(`[name="${target.on}"]`)
    ;(field ?? panel.current)?.focus()
    field?.scrollIntoView?.({ block: 'nearest' }) // the focus alone only shows the cursor of a text field
  }, [target])
  // This one leaves the focus on the button, and can be above the screen.
  useEffect(() => {
    if (error?.at === 'buttons') panel.current?.querySelector('.alert')?.scrollIntoView?.({ block: 'nearest' })
  }, [error])

  // The claim can also end without this page: after 30 minutes, or because the referral was run again.
  const held = useRef(mine)
  const givingUp = useRef(false)
  useEffect(() => {
    if (held.current && !mine) {
      if (!givingUp.current) setSaid({ text: 'You no longer hold this referral.' })
      if (document.activeElement === document.body) panel.current?.focus()
    }
    held.current = mine
  }, [mine])

  // A decision can be saved although its answer got lost on the way.
  const isSaved = review?.decision && review.by.id === me.id && review.note === note.trim()
  useEffect(() => {
    if (isSaved && note) onDraft(NO_DRAFT)
  }, [isSaved, note, onDraft])

  const run = async (action: Action) => {
    if (sending) return
    setError(null)
    setSaid(null)
    givingUp.current = action.verb !== 'take'
    const outcome = await onAct(action)
    if (!outcome) return
    if (outcome.error) {
      givingUp.current = false
      setError({ at: outcome.conflict || action.verb === 'take' ? 'panel' : 'buttons', text: outcome.error, about: outcome.conflict ? undefined : state })
      if (outcome.conflict) setTarget({ on: 'panel' })
      return
    }
    if (action.verb === 'decide') onDraft(NO_DRAFT)
    setSaid({ text: action.verb === 'decide' && action.decision === 'ask_office' ? ASKED : DONE[action.verb] })
    setTarget({ on: action.verb === 'take' ? 'note' : 'panel' })
  }

  const length = [...note.trim()].length // as the server counts, not as two halves of an emoji
  const refuse = (at: Place, text: string) => {
    setError({ at, text, about: state })
    setTarget({ on: at })
  }
  const decide = (decision: Decision) => {
    const { agent, wrong } = draft
    const asks = decision === 'ask_office'
    if (!note.trim()) return refuse('note', 'Write a note first: how was it settled, or what is missing?')
    if (length > MAX_NOTE) return refuse('note', `Shorten the note to ${MAX_NOTE} characters. It has ${length}.`)
    if (!agent) return refuse('agent', 'Say whether the agent was right.')
    if (agent === 'wrong' && !wrong.length) return refuse('wrong', 'Choose what was wrong, one or more.')
    if (asks && !panel.current?.querySelector<HTMLInputElement>('[name="follow-up"]')?.validity.valid) {
      return refuse('follow-up', `Choose a follow-up date from ${dayOf(dates.min)} to ${dayOf(dates.max)}.`)
    }
    const agent_wrong = agent === 'wrong' ? wrong : []
    return run({ verb: 'decide', decision, note: note.trim(), agent, agent_wrong, follow_up_on: asks ? followUp : null })
  }
  // Beside what it is about, because the form is longer than a phone's screen. Without the form, on top.
  const alertAt = (place: Place) =>
    error &&
    (mine ? error.at : 'panel') === place && (
      <p className="alert" role="alert">
        {error.text}
      </p>
    )

  const before = history.filter(({ by, taken_at }) => !(by.id === review?.by.id && taken_at === review?.taken_at))
  return (
    <>
      <section className="review" aria-label="Review" ref={panel} tabIndex={-1}>
        {(task.state === 'todo' || task.state === 'waiting') && (
          <>
            {review ? (
              <>
                <Decided review={review} me={me} />
                <p>{isDue(task) ? 'The follow-up date has come. Take it to decide.' : 'Take it now if the office has answered.'}</p>
              </>
            ) : (
              <p>Nobody holds this referral. Take it to decide.</p>
            )}
            <ActionButton primary sending={sending} onPress={() => run({ verb: 'take' })}>
              Take
            </ActionButton>
          </>
        )}
        {task.state === 'taken' && review && (
          <p>
            {mine ? 'You have' : `${review.by.name} has`} held this for {heldFor(review.taken_at)}.{' '}
            {!mine && 'After 30 minutes without activity, anyone can take it.'}
          </p>
        )}
        {task.state === 'taken' && review && !mine && isManager && (
          <StepIn hint={`${hint}-step-in`} sending={sending} onPress={() => run({ verb: 'release' })}>
            {`Release ${review.by.name}'s task`}
          </StepIn>
        )}
        {task.state === 'done' && review && (
          <>
            <Decided review={review} me={me} />
            {review.by.id === me.id ? (
              <ActionButton sending={sending} onPress={() => run({ verb: 'reopen' })}>
                Reopen
              </ActionButton>
            ) : isManager ? (
              <StepIn hint={`${hint}-step-in`} sending={sending} onPress={() => run({ verb: 'reopen' })}>
                {`Reopen ${review.by.name}'s decision`}
              </StepIn>
            ) : (
              <p className="meta">Only {review.by.name} or a manager can reopen it.</p>
            )}
          </>
        )}
        {alertAt('panel')}
        {(mine || note.trim() !== '') && !isSaved && (
          <div className="field">
            <label htmlFor="note">How was it settled, or what is missing?</label>
            {alertAt('note')}
            <textarea
              id="note"
              name="note"
              rows={4}
              value={note}
              readOnly={!mine || sending}
              aria-required="true"
              aria-describedby={`${hint}-note`}
              onChange={(event) => onDraft({ ...draft, note: event.target.value })}
            />
            <p className="meta" id={`${hint}-note`}>
              {mine ? `A note is required, up to ${MAX_NOTE} characters.${length > MAX_NOTE ? ` This one has ${length} of ${MAX_NOTE} characters.` : ''}` : 'This note is not saved, because you no longer hold the referral.'}
            </p>
            {!mine && (
              <ActionButton
                sending={sending}
                onPress={() => {
                  onDraft(NO_DRAFT)
                  setTarget({ on: 'panel' })
                }}
              >
                Discard note
              </ActionButton>
            )}
          </div>
        )}
        {mine && (
          <>
            <AgentQuestion
              draft={draft}
              onDraft={onDraft}
              disabled={sending}
              agentAlert={alertAt('agent')}
              wrongAlert={alertAt('wrong')}
            />
            {alertAt('buttons')}
            <ul className="decisions" aria-label="Decide">
              {(Object.keys(DECISIONS) as Decision[]).map((decision) => (
                <li key={decision}>
                  <ActionButton primary sending={sending} describedBy={`${hint}-${decision}`} onPress={() => decide(decision)}>
                    {DECISIONS[decision].button}
                  </ActionButton>
                  <span className="meta" id={`${hint}-${decision}`}>
                    {DECISIONS[decision].means}
                  </span>
                  {decision === 'ask_office' && (
                    <div className="field">
                      <label htmlFor="follow-up">Follow up on</label>
                      {alertAt('follow-up')}
                      <input
                        id="follow-up"
                        name="follow-up"
                        type="date"
                        required
                        min={dates.min}
                        max={dates.max}
                        value={followUp}
                        disabled={sending}
                        onChange={(event) => onDraft({ ...draft, followUp: event.target.value })}
                      />
                    </div>
                  )}
                </li>
              ))}
            </ul>
            <p className="meta">
              Your decision is only recorded here. Nobody is contacted, so call or fax the doctor's office yourself. The patient
              record doesn't change.
            </p>
            <ActionButton sending={sending} onPress={() => run({ verb: 'release' })}>
              Release
            </ActionButton>
          </>
        )}
        <p className="note" role="status">
          {sending ? (waking ? WAKING : 'Saving') : said?.text}
        </p>
      </section>
      {before.length > 0 && (
        <section className="review">
          <h3 id={`${hint}-history`}>History</h3>
          <ol className="history" aria-labelledby={`${hint}-history`}>
            {before.map((past) => (
              <PastReview key={`${past.by.id} ${past.taken_at}`} review={past} me={me} />
            ))}
          </ol>
        </section>
      )}
    </>
  )
}

/** A note that was never saved, on a referral that has left the queue. */
export function LeftNote({ note, onDiscard }: { note: string; onDiscard: () => void }) {
  return (
    <div className="review">
      <div className="field">
        <label htmlFor="note">How was it settled, or what is missing?</label>
        <textarea id="note" rows={4} value={note} readOnly aria-describedby="note-left" />
        <p className="meta" id="note-left">
          This note is not saved, because the referral has left the queue.
        </p>
        <ActionButton sending={false} onPress={onDiscard}>
          Discard note
        </ActionButton>
      </div>
    </div>
  )
}

type ButtonProps = {
  sending: boolean
  onPress: () => unknown
  children: string
  primary?: boolean
  describedBy?: string
}

/** Ignores the second click of a double click: by then another button may have taken this one's place. */
function ActionButton({ sending, onPress, children, primary, describedBy }: ButtonProps) {
  return (
    <button
      type="button"
      className={primary ? 'primary' : 'plain'}
      aria-disabled={sending}
      aria-describedby={describedBy}
      onClick={(event) => event.detail < 2 && !sending && void onPress()}
    >
      {children}
    </button>
  )
}

/** A manager's button for what is somebody else's. */
function StepIn({ hint, ...button }: Pick<ButtonProps, 'sending' | 'onPress' | 'children'> & { hint: string }) {
  return (
    <div>
      <ActionButton {...button} describedBy={hint} />
      <p className="meta" id={hint}>
        Anyone can take it then. The history will show your name.
      </p>
    </div>
  )
}

/** The decision and everything that was said with it. */
function Decided({ review, me }: { review: Review; me: Person }) {
  return (
    <>
      <p>
        <strong>{decidedLine(review, me)}</strong>
      </p>
      <Said review={review} />
    </>
  )
}

function Said({ review }: { review: Review }) {
  const agent = agentLine(review)
  return (
    <>
      {review.note && <blockquote>{review.note}</blockquote>}
      {agent && <p>{agent}</p>}
      {review.follow_up_on && <p>Follow-up date: {dayOf(review.follow_up_on)}</p>}
    </>
  )
}

function PastReview({ review, me }: { review: Review; me: Person }) {
  const decided = decidedLine(review, me)
  const closed = closedLine(review, me)
  return (
    <li>
      <p>
        {review.by.id === me.id ? 'You' : review.by.name} took it, {receivedAt(review.taken_at)}.
      </p>
      {decided && <p>{decided}.</p>}
      <Said review={review} />
      {closed && <p className="meta">{closed}.</p>}
    </li>
  )
}
