import { COLUMN } from '@/components/TurnActions'
import { phaseLabel, round, ROUND, type LearnView } from '@/lib/learn'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

/** The round the learner is in: a segment per answered question (a second try adds none), and the way back to the
 * reviews of finished rounds. */
export function RoundBar({ view, onReview }: { view: LearnView; onReview: (round: number) => void }) {
  const { number, done } = round(view)
  // Capped: a round open since rounds were longer, or one whose second try was skipped, can hold more than ROUND answers.
  const question = Math.min(view.second_try ? done : done + 1, ROUND)
  const answered = view.second_try ? question : question - 1
  const last = view.rounds[number - 2]
  if (view.phase === 'mastered' && view.next_action === 'review' && number === 1) return null
  return (
    <section aria-label="Round" className="border-b border-border bg-card md:border-b-0">
      <div className={cn(COLUMN, 'py-2.5')}>
        <div className="flex items-baseline justify-between gap-3 text-[13px]">
          <span className="min-w-0 truncate text-graphite">
            <span className="font-medium text-ink">Round {number}</span> · {phaseLabel(view.phase)}</span>
          <span className="shrink-0 text-graphite tabular-nums">Question {question} of {ROUND}{view.second_try && ' · Second try'}</span>
        </div>
        <div role="progressbar" aria-label={`Round ${number}`} aria-valuemin={0} aria-valuemax={ROUND} aria-valuenow={answered}
          aria-valuetext={`${answered} of ${ROUND} answered`} className="mt-1.5 flex gap-1">
          {Array.from({ length: ROUND }, (_, i) => (
            <span key={i} className={cn('h-1.5 flex-1 rounded-full transition-colors duration-500',
              i < answered ? 'bg-pine' : i < question ? 'bg-pine/30' : 'bg-ink/[0.08]')} />
          ))}
        </div>
        {last && (
          <p className="mt-1.5 text-[13px] text-graphite">
            Round {number - 1}: {last.filter((r) => r === 'correct').length} of {last.length} right.{' '}
            <button type="button" onClick={() => onReview(number - 1)} className={cn('rounded text-pine underline', FOCUS)}>See the review</button></p>
        )}
      </div>
    </section>
  )
}
