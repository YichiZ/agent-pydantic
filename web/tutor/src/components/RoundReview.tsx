import { AnswerMarkdown } from '@/components/ChatPane'
import { Button } from '@/components/ui/button'
import { ROUND, roundCount, type LearnView, type ReviewItem } from '@/lib/learn'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

const GRADES: Record<ReviewItem['result'], { label: string; dot: string; badge: string }> = {
  correct: { label: 'Right', dot: 'bg-pine', badge: 'border-pine/35 bg-pine/[0.06] text-pine' },
  partial: { label: 'Partly right', dot: 'bg-highlighter', badge: 'border-graphite/40 text-ink' },
  wrong: { label: 'Missed', dot: 'bg-red-pencil', badge: 'border-red-pencil/40 bg-red-pencil/[0.06] text-red-pencil' },
}
const grade = (result: string) => GRADES[result as ReviewItem['result']] ?? GRADES.wrong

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
        <div className="mx-auto w-full max-w-3xl px-4 py-6 sm:py-8">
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
              {review.items.map((item, i) => <li key={i}><Item item={item} number={i + 1} /></li>)}
            </ol>
          ) : error ? (
            <div className="mt-7">
              <p role="alert" className="text-sm text-destructive">The review isn't ready: {error}</p>
              <Button type="button" variant="outline" className="mt-3" onClick={onRetry}>Try again</Button>
            </div>
          ) : <p role="status" className="mt-7 text-sm text-graphite">Writing the real answers. This takes about 15 seconds…</p>}
        </div>
      </div>
      <div className="border-t bg-white">
        <div className="mx-auto flex w-full max-w-3xl items-center justify-between gap-3 px-4 py-3">
          <p className="text-[13px] text-graphite">Saved with this chapter.</p>
          <Button type="button" onClick={onClose}>Continue</Button>
        </div>
      </div>
    </section>
  )
}

function Item({ item, number }: { item: ReviewItem; number: number }) {
  const { label, badge } = grade(item.result)
  return (
    <article className="rounded-xl border bg-white p-4">
      <div className="flex items-start justify-between gap-3">
        <h4 className="text-[15px] leading-snug font-medium text-ink">{number}. {item.question}</h4>
        <span className={cn('shrink-0 rounded-full border px-2 py-px text-xs font-medium', badge)}>{label}</span>
      </div>
      <dl className="mt-3 grid gap-3 text-sm leading-relaxed">
        <div><dt className="text-xs text-graphite">Your answer</dt>
          <dd className="whitespace-pre-wrap text-ink">{item.reply}</dd></div>
        <div className="border-l-2 border-pine pl-3"><dt className="text-xs text-graphite">Real answer</dt>
          <dd className="text-ink"><AnswerMarkdown text={item.answer} /></dd></div>
        {item.missing && <div><dt className="text-xs text-graphite">What was missing</dt><dd className="text-ink">{item.missing}</dd></div>}
      </dl>
      {item.raised && <p className="mt-3 text-[13px] text-pine">
        Marked partly right at first. On a second look, your answer was complete.</p>}
    </article>
  )
}
