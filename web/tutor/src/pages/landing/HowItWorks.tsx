import { useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { Cite, Container, Heading } from './ui'
import { FOCUS, delay } from './styles'

const STEPS = [
  { id: 'ask', title: 'Ask', body: 'Ask in plain English. Every claim is cited to the page, and anything from outside the sources is labeled.' },
  { id: 'quiz', title: 'Get quizzed', body: 'Say “quiz me”, or “quiz me on chapter 4”. One question at a time, on the sections you haven’t seen or keep missing.' },
  { id: 'grade', title: 'See what you missed', body: 'Answer in your own words. It grades you 0, 1 or 2, says what you got right and what you missed, and cites where to reread.' },
] as const
type StepId = (typeof STEPS)[number]['id']

function Frame({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="rounded-[14px] border border-border bg-card text-[14px] leading-[1.6] text-ink shadow-[0_1px_1px_rgb(24_34_43/0.04),0_12px_32px_-16px_rgb(24_34_43/0.14)]">
      <div className="border-b border-border px-5 py-3 text-[12.5px] text-graphite">{label}</div>
      <div className="space-y-4 p-5 sm:p-6">{children}</div>
    </div>
  )
}

const UserLine = ({ children }: { children: ReactNode }) => (
  <p className="ml-auto max-w-[85%] rounded-[12px] rounded-br-[4px] bg-secondary px-3 py-2">{children}</p>
)

function AskPreview() {
  return (
    <Frame label="Systems design prep">
      <UserLine>How many replicas should acknowledge a write before I return success?</UserLine>
      <div className="space-y-3">
        <p>
          Wait for a majority of replicas, so any later read quorum overlaps at least one copy that has the write{' '}
          <Cite path="Interview Handbook › Replication › Quorums, p. 141">Interview Handbook, p. 141</Cite>.
        </p>
        <p>
          One acknowledgement from the leader is enough if you can accept losing the last few seconds of writes when it
          fails <Cite path="Systems Primer › Leader-based replication › Asynchronous followers, p. 58">Systems Primer, p. 58</Cite>.
        </p>
        <p className="border-l-2 border-ink/20 pl-3 text-graphite">
          The two sources disagree here. The Handbook treats a majority as the default; the Primer treats it as a cost
          you pay only when losing recent writes is unacceptable.
        </p>
      </div>
    </Frame>
  )
}

function QuizPreview() {
  return (
    <Frame label="Quiz me on chapter 4">
      <p className="text-[12.5px] text-graphite">From Caching › Write policies, a section you haven’t been quizzed on.</p>
      <p className="font-serif text-[clamp(1.25rem,2.2vw,1.5rem)] leading-[1.35] font-[450] tracking-[-0.01em]">
        A profile service reads each record about fifty times for every write, and it can’t lose a write. Which write
        policy would you choose, and why?
      </p>
      <div className="rounded-[10px] border border-input px-3 py-2.5 text-graphite">Answer in your own words</div>
    </Frame>
  )
}

function GradePreview() {
  return (
    <Frame label="Quiz me on chapter 4">
      <div className="flex items-start gap-4 sm:gap-6">
        <p className="min-w-0 flex-1 rounded-[12px] bg-secondary px-3.5 py-2.5">
          Write-through, because the cache and the database stay in step. Write-back would work too,{' '}
          <span className="relative whitespace-nowrap">
            since it’s always faster
            <svg aria-hidden="true" viewBox="0 0 100 8" preserveAspectRatio="none" className="absolute -bottom-1.5 left-0 h-2 w-full overflow-visible">
              <path className="ld-stroke" style={delay(250)} pathLength={1} d="M1 5 C 20 2, 35 7, 52 4 S 85 3, 99 5" fill="none" stroke="var(--red-pencil)" strokeWidth="1.8" strokeLinecap="round" />
            </svg>
          </span>
          .
        </p>
        <div className="relative -mt-2 shrink-0 px-5 py-3.5 text-center font-serif text-red-pencil italic">
          <svg aria-hidden="true" viewBox="0 0 80 56" preserveAspectRatio="none" className="absolute inset-0 size-full overflow-visible">
            <path className="ld-stroke" style={delay(700)} pathLength={1} d="M60 4 C 30 -1, 2 8, 2 28 C 2 50, 60 57, 76 36 C 84 20, 70 3, 42 5" fill="none" stroke="var(--red-pencil)" strokeWidth="1.6" strokeLinecap="round" />
          </svg>
          <span className="block text-[26px] leading-none tabular-nums">1/2</span>
          <span className="block text-[15px]">Partial</span>
        </div>
      </div>
      <dl className="space-y-3 border-t border-border pt-4">
        <div>
          <dt className="font-medium text-pine">Got right</dt>
          <dd>Write-through, and why: every write reaches the store before it’s acknowledged.</dd>
        </div>
        <div>
          <dt className="font-medium text-red-pencil">Missed</dt>
          <dd>
            Write-back loses any write not yet flushed when the cache fails, which rules it out here. Its speed only
            matters on write-heavy loads <Cite path="Interview Handbook › Caching › Write policies, p. 112">Interview Handbook, p. 112</Cite>.
          </dd>
        </div>
      </dl>
      <p className="text-[12.5px] text-graphite">Grade saved. Later quizzes will favor this section.</p>
    </Frame>
  )
}

const PREVIEWS: Record<StepId, () => ReactNode> = { ask: AskPreview, quiz: QuizPreview, grade: GradePreview }

export function HowItWorks() {
  const [active, setActive] = useState<StepId>('ask')
  const tabs = useRef<(HTMLButtonElement | null)[]>([])
  const panels = useRef<HTMLDivElement>(null)

  function onKey(e: KeyboardEvent, i: number) {
    const moves: Record<string, number> = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }
    const target = e.key === 'Home' ? 0 : e.key === 'End' ? STEPS.length - 1
      : e.key in moves ? (i + moves[e.key] + STEPS.length) % STEPS.length : null
    if (target === null) return
    e.preventDefault()
    setActive(STEPS[target].id)
    tabs.current[target]?.focus()
  }

  // On one column the panel sits under the tabs: bring it up if picking a step left it below the fold.
  function onClick(id: StepId) {
    setActive(id)
    const el = panels.current
    if (el && window.innerWidth < 768 && el.getBoundingClientRect().top > window.innerHeight) {
      el.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
    }
  }

  return (
    <section id="how-it-works" aria-labelledby="how-heading" className="scroll-mt-20 pt-24 pb-10 md:pt-32 md:pb-12">
      <Container>
        <Heading id="how-heading" className="max-w-[18ch]">Ask, get quizzed, see the gap.</Heading>
        <div className="mt-12 grid gap-10 md:mt-16 md:grid-cols-12 md:gap-12">
          <div role="tablist" aria-orientation="vertical" aria-label="How it works" className="md:col-span-5">
            {STEPS.map((s, i) => {
              const on = s.id === active
              return (
                <button
                  key={s.id}
                  ref={(el) => { tabs.current[i] = el }}
                  role="tab"
                  id={`step-${s.id}`}
                  aria-selected={on}
                  aria-controls={`panel-${s.id}`}
                  tabIndex={on ? 0 : -1}
                  onClick={() => onClick(s.id)}
                  onKeyDown={(e) => onKey(e, i)}
                  className={cn(
                    'group -mx-3 flex gap-5 border-t border-l-2 border-t-border px-3 py-6 text-left last:border-b last:border-b-border',
                    on ? 'border-l-pine' : 'border-l-transparent',
                    FOCUS, 'focus-visible:rounded-md focus-visible:ring-offset-0',
                  )}
                >
                  <span className={cn('font-serif text-[22px] leading-none tabular-nums', on ? 'text-pine' : 'text-graphite')}>
                    {i + 1}
                  </span>
                  <span>
                    <span className={cn('block font-serif text-[24px] leading-tight font-[450] tracking-[-0.01em]', on ? 'text-ink' : 'text-graphite group-hover:text-ink')}>
                      {s.title}
                    </span>
                    <span className={cn('mt-2 block text-[16px] leading-[1.6] text-graphite', !on && 'hidden md:block')}>
                      {s.body}
                    </span>
                  </span>
                </button>
              )
            })}
          </div>
          {/* All panels share one grid cell, so the tallest sets the height and switching never jumps. */}
          <div ref={panels} className="grid scroll-mt-20 md:col-span-7">
            {STEPS.map((s) => {
              const on = s.id === active
              const Preview = PREVIEWS[s.id]
              return (
                <div
                  key={s.id}
                  id={`panel-${s.id}`}
                  role="tabpanel"
                  aria-labelledby={`step-${s.id}`}
                  tabIndex={on ? 0 : -1}
                  inert={!on}
                  className={cn('col-start-1 row-start-1 rounded-[14px]', FOCUS, !on && 'invisible')}
                >
                  {/* Remounted on open so its entrance and pencil strokes play each time. */}
                  <div key={String(on)} className={on ? 'ld-in' : undefined}><Preview /></div>
                </div>
              )
            })}
          </div>
        </div>
      </Container>
    </section>
  )
}
