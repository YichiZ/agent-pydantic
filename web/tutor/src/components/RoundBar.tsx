import { phaseLabel, round, ROUND, type LearnView } from '@/lib/learn'
import { cn } from '@/lib/utils'

/** The round of ten questions the learner is in: a segment per answered question, and how the last round went. */
export function RoundBar({ view }: { view: LearnView }) {
  if (view.phase === 'mastered' && view.next_action === 'review') return null
  const { number, done, last } = round(view.results)
  const gaps = view.subskills.reduce((n, s) => n + s.gaps.length, 0)
  return (
    <section aria-label="Round" className="border-b border-border bg-white">
      <div className="mx-auto w-full max-w-3xl px-4 py-2.5">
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
        {last && (
          <p role="status" className="mt-1.5 text-[13px] text-graphite">
            Round {last.number} done: {last.correct} of {ROUND} right, {gaps} open {gaps === 1 ? 'gap' : 'gaps'}.</p>
        )}
      </div>
    </section>
  )
}
