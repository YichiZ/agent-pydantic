import { useEffect, useRef, useState, type KeyboardEvent, type RefObject } from 'react'
import { RequestError, useWaking, type Answer, type Citation } from '../api.ts'
import { WAKING } from '../labels.ts'
import { useLeaveWarning } from '../leave.ts'
import { useStaff } from '../session.ts'

const MAX_QUESTION = 500

/** Where a citation leads: an address on this page, and the quote to mark there. A patient record leads nowhere. */
type Source = { label: string; hash: string | null; citation: Citation | null }
type Turn = { question: string; paragraphs?: { text: string; sources: Source[] }[]; error?: string }

type Question = { chat_id?: string; question: string; run_id?: string }

type Props = {
  /** The referral or run on screen. */
  open: { id: string; isRun: boolean } | null
  /** The citation marked on the page now. */
  active: unknown
  box: RefObject<HTMLTextAreaElement | null>
  onAsk: (body: Question, signal: AbortSignal) => Promise<{ chat_id: string | null; answer: Answer }>
  onCite: (hash: string, citation: Citation | null) => void
}

function paragraphsOf(answer: Answer, runId: string | null): Turn['paragraphs'] {
  if (answer.not_found) return [{ text: "The referrals don't say.", sources: [] }]
  return answer.paragraphs.map(({ text, cites }) => ({
    text,
    sources: cites.map(({ job_id, page, quote, boxes, label }) => ({
      label,
      // Kept with the answer: the run may no longer be the one on screen when the citation is clicked.
      hash: job_id && (job_id === runId ? `run-${job_id}` : job_id),
      // The server rejects an answer whose quote isn't on its page.
      citation: page !== null && quote !== null ? { page, quote, found: true, boxes: boxes ?? [] } : null,
    })),
  }))
}

/** A question that was refused because the session had ended, until its writer signs in again. */
let kept: { userId: string; text: string } | null = null

export function Chat({ open, active, box, onAsk, onCite }: Props) {
  const [turns, setTurns] = useState<Turn[]>([])
  const { userId } = useStaff()
  const [question, setQuestion] = useState(() => (kept?.userId === userId ? kept.text : ''))
  useEffect(() => {
    kept = null
  }, [])
  const [asking, setAsking] = useState<string | null>(null)
  const chatId = useRef<string>(undefined)
  const request = useRef<AbortController>(null)
  const log = useRef<HTMLDivElement>(null)
  const waking = useWaking(asking !== null)
  const [refused, setRefused] = useState<'empty' | 'long' | null>(null)
  const { length } = [...question.trim()] // as the server counts, not as two halves of an emoji
  const tooLong = length > MAX_QUESTION
  useLeaveWarning(length > 0)

  // Show the newest question at the top, so that a long answer is read from its start.
  useEffect(() => {
    const last = log.current?.querySelector<HTMLElement>('.turn:last-of-type')
    if (!last) return
    log.current?.scrollIntoView?.({ block: 'nearest' }) // with large text the panel itself scrolls
    log.current?.scrollTo({ top: last.offsetTop })
  }, [turns, asking])

  const ask = async () => {
    const text = question.trim()
    if (asking !== null) return
    setRefused(!text ? 'empty' : tooLong ? 'long' : null)
    if (!text) return box.current?.focus()
    if (tooLong) return
    const controller = new AbortController()
    request.current = controller
    setAsking(text)
    setQuestion('')
    let turn: Turn
    try {
      const body = { chat_id: chatId.current, question: text, run_id: open?.id }
      const { chat_id, answer } = await onAsk(body, controller.signal)
      turn = { question: text, paragraphs: paragraphsOf(answer, open?.isRun ? open.id : null) }
      if (!controller.signal.aborted) chatId.current = chat_id ?? undefined // null: this answer couldn't be saved
    } catch (error) {
      const message = error instanceof RequestError ? error.message : "The server's answer couldn't be read."
      turn = { question: text, error: message }
      if (!controller.signal.aborted && error instanceof RequestError && error.status === 401) kept = { userId, text }
    }
    if (controller.signal.aborted) return // the chat was cleared
    if (turn.error) setQuestion((typed) => typed || text)
    setTurns((previous) => [...previous, turn])
    setAsking(null)
  }

  const clear = () => {
    request.current?.abort()
    chatId.current = undefined
    setTurns([])
    setAsking(null)
    setRefused(null)
    box.current?.focus()
  }

  const onKeyDown = (event: KeyboardEvent) => {
    if (event.key !== 'Enter' || event.shiftKey || event.nativeEvent.isComposing) return
    event.preventDefault()
    void ask()
  }

  return (
    <>
      <div className="log" ref={log} role="log" aria-label="Questions and answers" tabIndex={0}>
        {turns.map((turn, index) => (
          <ChatTurn key={index} turn={turn} active={active} onCite={onCite} />
        ))}
        {asking !== null && <ChatTurn turn={{ question: asking }} active={active} onCite={onCite} />}
      </div>
      <p className="note" role="status">
        {asking !== null && (waking ? WAKING : 'Looking it up')}
      </p>
      <form
        onSubmit={(event) => {
          event.preventDefault()
          void ask()
        }}
      >
        <label htmlFor="question">Your question</label>
        {refused === 'empty' && (
          <p className="alert" role="alert">
            Write a question first.
          </p>
        )}
        {refused === 'long' && tooLong && (
          <p className="alert" role="alert">
            Shorten the question to {MAX_QUESTION} characters. It has {length}.
          </p>
        )}
        <textarea
          id="question"
          ref={box}
          rows={2}
          aria-describedby="question-length"
          value={question}
          onChange={(event) => {
            setQuestion(event.target.value)
            if (refused === 'empty') setRefused(null)
          }}
          onKeyDown={onKeyDown}
        />
        <p className="note" id="question-length">
          {tooLong && `This one has ${length} of ${MAX_QUESTION} characters.`}
        </p>
        <div className="actions">
          <button type="submit" className="primary" aria-disabled={asking !== null}>
            Ask
          </button>
          <button type="button" className="plain" onClick={clear}>
            New chat
          </button>
        </div>
      </form>
    </>
  )
}

type TurnProps = { turn: Turn } & Pick<Props, 'active' | 'onCite'>

/** The answer is the model's, and a fax can influence it, so it is only ever shown as text. */
function ChatTurn({ turn, active, onCite }: TurnProps) {
  return (
    <div className="turn">
      <p className="question">
        <span className="hidden">You asked: </span>
        {turn.question}
      </p>
      {turn.paragraphs?.map(({ text, sources }, index) => (
        <div key={index} className="answer">
          <p>{text}</p>
          {sources.length > 0 && (
            <ul aria-label="Sources">
              {sources.map(({ label, hash, citation }, at) => (
                <li key={at}>
                  {hash ? (
                    <button
                      type="button"
                      className="cite"
                      aria-pressed={citation ? citation === active : undefined}
                      onClick={() => onCite(hash, citation)}
                    >
                      {label}
                      {citation && <span className="hidden">: “{citation.quote}”</span>}
                    </button>
                  ) : (
                    <span className="meta">{label}</span>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
      {turn.error && <p className="alert">{turn.error}</p>}
    </div>
  )
}
