import { useRef, useState, type KeyboardEvent, type ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { Cite, Container, Heading } from './ui'
import { FOCUS } from './styles'
import { BookOpen, CornerDownRight, FileText, Lightbulb, Link2 } from 'lucide-react'
import { QuizLabel } from '@/components/TurnActions'

const STEPS = [
  { id: 'project', title: 'Make a project', body: 'Each project has its own Knowledge Base. Add PDFs and web links; they’re indexed in the background while you keep working. Your first project comes with the Agentic System Design course.' },
  { id: 'ask', title: 'Ask', body: 'Ask in plain English. Every claim is cited to the section and page it came from, and each answer ends with a few follow-ups you can tap.' },
  { id: 'quiz', title: 'Get quizzed', body: 'Say “quiz me on chapter 4”. One question at a time, answered in your own words and graded 0, 1 or 2, with where to reread. Stuck? I don’t know, Hint and End quiz are one tap away.' },
] as const
type StepId = (typeof STEPS)[number]['id']

function Frame({ label, children }: { label: ReactNode; children: ReactNode }) {
  return (
    <div className="rounded-[14px] border border-border bg-card text-[14px] leading-[1.6] text-ink shadow-[0_1px_1px_rgb(24_34_43/0.04),0_12px_32px_-16px_rgb(24_34_43/0.14)]">
      <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-3 text-[12.5px] text-graphite">{label}</div>
      <div className="space-y-4 p-5 sm:p-6">{children}</div>
    </div>
  )
}

const UserLine = ({ children }: { children: ReactNode }) => (
  <p className="ml-auto max-w-[85%] rounded-[12px] rounded-br-[4px] bg-secondary px-3 py-2">{children}</p>
)

/** A pill drawn like the app's chips and quiz buttons, but inert: it's a picture of one. */
const Pill = ({ children }: { children: ReactNode }) => (
  <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-white px-3 py-1 text-[13px] leading-snug">{children}</span>
)

const SOURCES = [
  { name: 'Interview Handbook.pdf', kind: FileText, status: 'Indexing…' },
  { name: 'Caching at scale', kind: Link2, status: 'Ready · 84 passages' },
]
const LESSONS = ['Introduction', 'LLM Fundamentals', 'Context Engineering']

function ProjectPreview() {
  return (
    <Frame label={<><span className="font-medium text-ink">Knowledge Base</span><span className="tabular-nums">12.6 of 25 MB left</span></>}>
      <div>
        <p className="mb-1.5 text-[12.5px] text-graphite">Added by you</p>
        <ul className="divide-y divide-border rounded-[10px] border border-border">
          {SOURCES.map(({ name, kind: Icon, status }) => (
            <li key={name} className="flex items-center gap-3 px-3.5 py-2.5">
              <Icon aria-hidden="true" className="size-4 shrink-0 text-graphite" />
              <span className="min-w-0 flex-1 truncate">{name}</span>
              <span className={cn('shrink-0 text-[12.5px] tabular-nums', status.startsWith('Ready') ? 'text-pine' : 'text-graphite')}>{status}</span>
            </li>
          ))}
        </ul>
      </div>
      <div>
        <p className="mb-1.5 text-[12.5px] text-graphite">Agentic System Design · Starter</p>
        <ul className="divide-y divide-border rounded-[10px] border border-border">
          {LESSONS.map((l) => (
            <li key={l} className="flex items-center gap-3 px-3.5 py-2.5">
              <BookOpen aria-hidden="true" className="size-4 shrink-0 text-graphite" />
              <span className="min-w-0 flex-1 truncate">{l}</span>
              <span className="shrink-0 text-[12.5px] text-graphite">Open lesson ↗</span>
            </li>
          ))}
        </ul>
      </div>
    </Frame>
  )
}

function AskPreview() {
  return (
    <Frame label="System design prep">
      <UserLine>How many replicas should acknowledge a write before I return success?</UserLine>
      <div className="space-y-3">
        <p>
          Wait for a majority of replicas, so any later read quorum overlaps at least one copy that has the write{' '}
          <Cite path="Interview Handbook › Replication › Quorums, p. 141">Quorums, p. 141</Cite>.
        </p>
        <p>
          One acknowledgement from the leader is enough if you can accept losing the last few seconds of writes when it
          fails <Cite path="Systems Primer › Leader-based replication › Asynchronous followers, p. 58">Asynchronous followers, p. 58</Cite>.
        </p>
        <p className="border-l-2 border-ink/20 pl-3 text-graphite">
          The two sources disagree here. The Handbook treats a majority as the default; the Primer treats it as a cost
          you pay only when losing recent writes is unacceptable.
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        {['Quiz me on quorums', 'Why does a majority overlap?', 'Compare with leaderless'].map((c) => (
          <Pill key={c}><CornerDownRight aria-hidden="true" className="size-3.5 shrink-0 text-pine/70" />{c}</Pill>
        ))}
      </div>
    </Frame>
  )
}

function QuizPreview() {
  return (
    <Frame label="Quiz me on chapter 4">
      <div className="space-y-1.5 border-l-2 border-pine pl-3.5">
        <QuizLabel section="Caching › Write policies" />
        <p className="font-serif text-[clamp(1.15rem,2vw,1.35rem)] leading-[1.4] font-[450] tracking-[-0.01em]">
          A profile service reads each record about fifty times for every write, and it can’t lose a write. Which write
          policy would you choose, and why?
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-2">
        <Pill>I don’t know</Pill>
        <Pill><Lightbulb aria-hidden="true" className="size-3.5 shrink-0 text-pine/70" />Hint</Pill>
        <span className="px-3 text-[13px] text-graphite">End quiz</span>
      </div>
      <UserLine>Write-through, so the cache and the database stay in step. Write-back would work too, since it’s always faster.</UserLine>
      <div className="space-y-2">
        <p className="w-fit rounded-full border border-graphite/40 px-2 py-px text-xs font-medium tabular-nums">Partial 1/2</p>
        <p>
          Write-through is right. Write-back loses any write not yet flushed when the cache fails, which rules it out
          here <Cite path="Interview Handbook › Caching › Write policies, p. 112">Write policies, p. 112</Cite>.
        </p>
      </div>
    </Frame>
  )
}

const PREVIEWS: Record<StepId, () => ReactNode> = { project: ProjectPreview, ask: AskPreview, quiz: QuizPreview }

export function HowItWorks() {
  const [active, setActive] = useState<StepId>('project')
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
        <Heading id="how-heading" className="max-w-[18ch]">Add your sources, ask, get quizzed.</Heading>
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
                  {/* Remounted on open so its entrance plays each time. */}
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
