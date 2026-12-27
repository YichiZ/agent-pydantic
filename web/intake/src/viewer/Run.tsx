import { useEffect, useRef, useState } from 'react'
import { hasEnded, useWaking, type Run } from '../api.ts'
import { labelOf, outcomeOf, secondsOf, STEP_STATUSES, STEPS, WAKING } from '../labels.ts'

type StartProps = { onStart: () => Promise<{ id: string }>; onStarted: (id: string) => void }

/** The button that runs a referral from the list again. */
export function StartRun({ onStart, onStarted }: StartProps) {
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
      const { id } = await onStart()
      if (onScreen.current) onStarted(id) // else the reader has opened something else: leave them there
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
        It is only shown here: the result in the list and the work queue stay the same.
      </p>
      <p className="note" role="status">
        {waking && WAKING}
      </p>
    </div>
  )
}

type StepsProps = { run: Run; reconnecting?: string; publishedId?: string }

/** The steps of a run, as the server last reported them. */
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
        {hasEnded(run) ? `The run has ended: ${labelOf(outcomeOf(run))}.` : reconnecting && `${reconnecting} The run carries on without this page.`}
      </p>
      {hasEnded(run) && publishedId && (
        <p>
          <a href={`#${publishedId}`}>See the result in the list</a>
        </p>
      )}
    </div>
  )
}
