import { AnswerCard } from '@/components/AnswerCard'
import { COLUMN } from '@/components/TurnActions'
import { Button } from '@/components/ui/button'
import { GRADES, ROUND, roundCount, type Grade, type LearnView } from '@/lib/learn'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

const grade = (result: string) => GRADES[result as Grade] ?? GRADES.wrong

/** How a finished round went: the score at once, then each question with the learner's answer and the real one, as soon
 * as the review is written. */
export function RoundReview({ view, number, error, onRetry, onPick, onClose }: {
  view: LearnView; number: number; error: string; onRetry: () => void; onPick: (round: number) => void; onClose: () => void
}) {
  const results = view.results.slice((number - 1) * ROUND, number * ROUND)
  const count = (r: string) => results.filter((x) => x === r).length
  const review = view.reviews.find((r) => r.round === number)
  const latest = roundCount(view.results)
  const rounds = Array.from({ length: latest }, (_, i) => i + 1)
    .filter((n) => n === number || n === latest || view.reviews.some((r) => r.round === n))
  return (
    <section aria-label={`Round ${number} review`} className="flex min-h-0 flex-1 flex-col">
      <div className="flex-1 overflow-y-auto">
        <div className={cn(COLUMN, 'py-6 sm:py-8')}>
          {rounds.length > 1 && (
            <nav aria-label="Reviews" className="mb-5 flex flex-wrap gap-1.5">
              {rounds.map((n) => (
                <button key={n} type="button" onClick={() => onPick(n)} aria-current={n === number || undefined}
                  className={cn('rounded-full border px-3 py-1 text-[13px] text-graphite hover:text-ink',
                    'aria-current:border-pine aria-current:text-pine', FOCUS)}>Round {n}</button>
              ))}
            </nav>
          )}
          <p className="text-sm text-graphite">Round {number} review</p>
          <h3 className="mt-1 font-serif text-[1.75rem] leading-tight font-medium text-ink">
            You got {count('correct')} of {ROUND} right</h3>
          <div aria-hidden="true" className="mt-4 flex gap-1">
            {results.map((r, i) => <span key={i} className={cn('h-2 flex-1 rounded-full', grade(r).dot)} />)}
          </div>
          <p className="mt-2 text-sm text-graphite">
            {count('correct')} right, {count('partial')} partly right, {count('wrong')} missed</p>
          {review ? (
            <ol className="mt-7 flex flex-col gap-4">
              {review.items.map((item, i) => <li key={i}><AnswerCard item={item} number={i + 1} /></li>)}
            </ol>
          ) : error ? (
            <div className="mt-7">
              <p role="alert" className="text-sm text-destructive">The review isn't ready: {error}</p>
              <Button type="button" variant="outline" className="mt-3" onClick={onRetry}>Try again</Button>
            </div>
          ) : <p role="status" className="mt-7 text-sm text-graphite">Writing the real answers. This takes about 15 seconds…</p>}
        </div>
      </div>
      <div className="border-t bg-card">
        <div className={cn(COLUMN, 'flex items-center justify-between gap-3 py-3')}>
          <p className="text-[13px] text-graphite">Saved with this chapter.</p>
          <Button type="button" onClick={onClose}>Continue</Button>
        </div>
      </div>
    </section>
  )
}
