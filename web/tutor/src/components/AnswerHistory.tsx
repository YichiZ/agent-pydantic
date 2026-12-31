import { AnswerCard } from '@/components/AnswerCard'
import { Button } from '@/components/ui/button'
import { COLUMN } from '@/components/TurnActions'
import type { Answer, AnswerRound } from '@/lib/learn'
import { cn } from '@/lib/utils'

/** The questions of a round, without the second tries. */
const questions = (answers: Answer[]) => answers.filter((a) => !a.retry)

/** Every answer given in this chapter, the latest round first; a finished round's real answers come from its review. */
export function AnswerHistory({ rounds, onClose }: { rounds: AnswerRound[]; onClose: () => void }) {
  return (
    <section aria-label="Your answers" className="flex min-h-0 flex-1 flex-col">
      <div className="flex-1 overflow-y-auto">
        <div className={cn(COLUMN, 'py-6 sm:py-8')}>
          <h3 className="font-serif text-[1.75rem] leading-tight font-medium text-ink">Your answers</h3>
          <p className="mt-2 text-sm text-graphite">Every question you've answered in this chapter, newest round first.</p>
          {rounds.toReversed().map(({ number, finished, answers }) => (
            <section key={number} aria-labelledby={`answers-${number}`} className="mt-8">
              <div className="flex items-baseline justify-between gap-3">
                <h4 id={`answers-${number}`} className="text-base font-medium text-ink">Round {number}</h4>
                <span className="text-[13px] text-graphite">{finished
                  ? `${questions(answers).filter((a) => a.result === 'correct').length} of ${questions(answers).length} right`
                  : `${questions(answers).length} answered so far`}</span>
              </div>
              {!finished && <p className="mt-1 text-[13px] text-graphite">You'll see the real answers when the round ends.</p>}
              <ol className="mt-3 flex flex-col gap-4">
                {answers.map((a, i) => <li key={i}>
                  <AnswerCard item={a} number={questions(answers.slice(0, i + 1)).length} retry={a.retry} /></li>)}
              </ol>
            </section>
          ))}
        </div>
      </div>
      <div className="border-t bg-card">
        <div className={cn(COLUMN, 'flex justify-end py-3')}>
          <Button type="button" onClick={onClose}>Back to the chapter</Button>
        </div>
      </div>
    </section>
  )
}
