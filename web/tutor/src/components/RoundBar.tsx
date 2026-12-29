import { COLUMN } from '@/components/TurnActions'
import { phaseLabel, round, ROUND, type LearnView } from '@/lib/learn'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

/** The round of ten questions the learner is in: a segment per answered question, and the way back to
 * the reviews of finished rounds. */
export function RoundBar({ view, onReview }: { view: LearnView; onReview: (round: number) => void }) {
  const { number, done } = round(view.results)
  if (view.phase === 'mastered' && view.next_action === 'review' && number === 1) return null
  return (
    <section aria-label="Round" className="border-b border-border bg-card md:border-b-0">
      <div className={cn(COLUMN, 'py-2.5')}>
        <div className="flex items-baseline justify-between gap-3 text-[13px]">
          <span className="min-w-0 truncate text-graphite">
            <span className="font-medium text-ink">Round {number}</span> · {phaseLabel(view.phase)}</span>
          <span className="shrink-0 text-graphite tabular-nums">Question {done + 1} of {ROUND}</span>
        </div>
        <div role="progressbar" aria-label={`Round ${number}`} aria-valuemin={0} aria-valuemax={ROUND} aria-valuenow={done}
          aria-valuetext={`${done} of ${ROUND} answered`} className="mt-1.5 flex gap-1">
          {Array.from({ length: ROUND }, (_, i) => (
            <span key={i} className={cn('h-1.5 flex-1 rounded-full transition-colors duration-500',
              i < done ? 'bg-pine' : i === done ? 'bg-pine/30' : 'bg-ink/[0.08]')} />
          ))}
        </div>
        {number > 1 && (
          <p className="mt-1.5 text-[13px] text-graphite">
            Round {number - 1}: {view.results.slice((number - 2) * ROUND, (number - 1) * ROUND).filter((r) => r === 'correct').length} of {ROUND} right.{' '}
            <button type="button" onClick={() => onReview(number - 1)} className={cn('rounded text-pine underline', FOCUS)}>See the review</button></p>
        )}
      </div>
    </section>
  )
}
