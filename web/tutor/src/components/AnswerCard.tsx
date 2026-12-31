import { AnswerMarkdown } from '@/components/ChatPane'
import { GRADES, type ReviewItem } from '@/lib/learn'
import { cn } from '@/lib/utils'

/** One graded question: the learner's answer, how it went, and the real answer once its round is reviewed.
 * `retry`: the second try at question `number`, outside the score. */
export function AnswerCard({ item, number, retry }: { item: ReviewItem; number: number; retry?: boolean }) {
  const { label, badge } = GRADES[item.result]
  return (
    <article className="rounded-xl border bg-card p-4">
      <div className="flex items-start justify-between gap-3">
        <h4 className="text-[15px] leading-snug font-medium text-ink">{retry && <span className="block text-xs font-normal text-graphite">Second try at question {number}</span>}
          {!retry && `${number}. `}{item.question}</h4>
        <span className={cn('shrink-0 rounded-full border px-2 py-px text-xs font-medium', badge)}>{label}</span>
      </div>
      <dl className="mt-3 grid gap-3 text-sm leading-relaxed">
        <div><dt className="text-xs text-graphite">Your answer</dt>
          <dd className="whitespace-pre-wrap text-ink">{item.reply}</dd></div>
        {item.answer && <div className="border-l-2 border-pine pl-3"><dt className="text-xs text-graphite">Real answer</dt>
          <dd className="text-ink"><AnswerMarkdown text={item.answer} /></dd></div>}
        {item.missing && <div><dt className="text-xs text-graphite">What was missing</dt><dd className="text-ink">{item.missing}</dd></div>}
      </dl>
      {item.raised && <p className="mt-3 text-[13px] text-pine">
        Marked partly right at first. On a second look, your answer was complete.</p>}
    </article>
  )
}
