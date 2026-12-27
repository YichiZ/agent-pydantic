import { useId, type ReactNode } from 'react'
import type { AgentAnswer, Mistake } from './api.ts'
import type { Draft } from './draft.ts'
import { ANSWERS, MISTAKES } from './labels.ts'

type Props = {
  draft: Draft
  onDraft: (draft: Draft) => void
  disabled: boolean
  /** What is missing here, if anything, shown beside the question it is about. */
  agentAlert: ReactNode
  wrongAlert: ReactNode
}

/** "Was the agent right?", and if not, what was wrong. */
export function AgentQuestion({ draft, onDraft, disabled, agentAlert, wrongAlert }: Props) {
  const hint = useId()
  const mistakes = Object.keys(MISTAKES) as Mistake[]
  const tick = (mistake: Mistake, ticked: boolean) =>
    onDraft({ ...draft, wrong: mistakes.filter((each) => (each === mistake ? ticked : draft.wrong.includes(each))) })
  return (
    <>
      <fieldset disabled={disabled} aria-describedby={hint}>
        <legend>Was the agent right?</legend>
        <p className="meta" id={hint}>
          Yes means it was right to stop here and its facts are correct.
        </p>
        {agentAlert}
        <div className="options">
          {(Object.keys(ANSWERS) as AgentAnswer[]).map((agent) => (
            <label key={agent}>
              <input type="radio" name="agent" required checked={draft.agent === agent} onChange={() => onDraft({ ...draft, agent })} />
              {ANSWERS[agent]}
            </label>
          ))}
        </div>
      </fieldset>
      {draft.agent === 'wrong' && (
        <fieldset disabled={disabled}>
          <legend>What was wrong?</legend>
          {wrongAlert}
          <div className="options">
            {mistakes.map((mistake) => (
              <label key={mistake}>
                <input
                  type="checkbox"
                  name="wrong"
                  checked={draft.wrong.includes(mistake)}
                  onChange={(event) => tick(mistake, event.target.checked)}
                />
                {MISTAKES[mistake]}
              </label>
            ))}
          </div>
        </fieldset>
      )}
    </>
  )
}
