import { AnswerCard } from '@/components/AnswerCard'
import { Button } from '@/components/ui/button'
import { COLUMN } from '@/components/TurnActions'
import { ROUND, type Answer } from '@/lib/learn'
import { cn } from '@/lib/utils'

/** Every answer given in this chapter, the latest round first; a finished round's real answers come from its review. */
export function AnswerHistory({ answers, onClose }: { answers: Answer[]; onClose: () => void }) {
  const rounds = Array.from({ length: Math.ceil(answers.length / ROUND) }, (_, i) =>
    ({ number: i + 1, items: answers.slice(i * ROUND, (i + 1) * ROUND) })).reverse()
  return (
    <section aria-label="Your answers" className="flex min-h-0 flex-1 flex-col">
      <div className="flex-1 overflow-y-auto">
        <div className={cn(COLUMN, 'py-6 sm:py-8')}>
          <h3 className="font-serif text-[1.75rem] leading-tight font-medium text-ink">Your answers</h3>
          <p className="mt-2 text-sm text-graphite">Every question you've answered in this chapter, newest round first.</p>
          {rounds.map(({ number, items }) => (
            <section key={number} aria-labelledby={`answers-${number}`} className="mt-8">
              <div className="flex items-baseline justify-between gap-3">
                <h4 id={`answers-${number}`} className="text-base font-medium text-ink">Round {number}</h4>
                <span className="text-[13px] text-graphite">{items.length < ROUND ? `${items.length} of ${ROUND} answered`
                  : `${items.filter((a) => a.result === 'correct').length} of ${ROUND} right`}</span>
              </div>
              {items.length < ROUND && <p className="mt-1 text-[13px] text-graphite">You'll see the real answers when the round ends.</p>}
              <ol className="mt-3 flex flex-col gap-4">
                {items.map((a, i) => <li key={i}><AnswerCard item={a} number={i + 1} /></li>)}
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
