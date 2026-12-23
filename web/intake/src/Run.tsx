import { useEffect, useRef, useState } from 'react'
import { hasEnded, startRun, useWaking, type Run } from './api.ts'
import { secondsOf, STEP_STATUSES, STEPS, WAKING } from './labels.ts'

/** The button that runs a published referral again. */
export function StartRun({ eventId, onStarted }: { eventId: string; onStarted: (id: string) => void }) {
  const [state, setState] = useState<{ starting: boolean; error?: string }>({ starting: false })
  const waking = useWaking(state.starting)
  const onScreen = useRef(false)
  useEffect(() => {
    onScreen.current = true
    return () => {
      onScreen.current = false
    }
  }, [])

  const start = async () => {
    if (state.starting) return
    setState({ starting: true })
    try {
      const { id } = await startRun(eventId)
      if (onScreen.current) onStarted(id) // else the visitor has opened something else: leave them there
    } catch (error) {
      setState({ starting: false, error: (error as Error).message })
    }
  }
  return (
    <div className="run">
      <button type="button" className="primary" aria-disabled={state.starting} onClick={start}>
        {state.starting ? 'Starting' : 'Run it again'}
      </button>
      {state.error && (
        <p className="alert" role="alert">
          {state.error}
        </p>
      )}
      <p className="meta">
        This runs the real agent and takes about 45 seconds, more if the server was asleep. The new result can be wrong.
      </p>
      <p className="note" role="status">
        {waking && WAKING}
      </p>
    </div>
  )
}

type StepsProps = { run: Run; reconnecting: boolean; publishedId?: string }

/** The steps of a visitor's run, as the server last reported them. */
export function RunSteps({ run, reconnecting, publishedId }: StepsProps) {
  return (
    <div className="run">
      <ol className="steps" aria-label="Steps" aria-live="polite">
        {run.steps.map(({ step, status, seconds }) => (
          <li key={step} data-status={status}>
            <span className="mark" aria-hidden="true">
              {STEP_STATUSES[status].mark}
            </span>
            {STEPS[step]} <span className="meta">{STEP_STATUSES[status].label}</span>
            {seconds !== null && status !== 'in_progress' && <span className="meta"> {secondsOf(seconds)}</span>}
          </li>
        ))}
      </ol>
      <p className="note" role="status">
        {reconnecting && "Can't reach the server. Reconnecting. The run carries on without this page."}
      </p>
      {hasEnded(run) && publishedId && (
        <p>
          <a href={`#${publishedId}`}>See the published result</a>
        </p>
      )}
    </div>
  )
}
