import { Lightbulb } from 'lucide-react'
import { SkillMap } from '@/components/SkillMap'
import type { LearnView } from '@/lib/learn'
import { Container, Heading } from './ui'

const PHASES = [
  ['Diagnostic', 'Five questions across the chapter. They find the specific ideas you’re missing, so you skip what you already know. Miss one and you get a second, easier try.'],
  ['Learning', 'One question at a time on those gaps, weakest part first. A gap closes only when you answer a fresh question on it without help.'],
  ['Final check', 'A question on every part, one that ties them together, and a teach-back: explain the chapter to a teammate who hasn’t read it.'],
  ['Mastered', 'Every part at your goal, with a short note on where you were weakest.'],
] as const

// A picture of a session in progress, drawn by the app's own skill map.
const VIEW: LearnView = {
  phase: 'learning', goal_level: 4, diagnostic_checks: 5, question_open: true, hint_used: false, next_action: 'answer', rounds: [[]], second_try: false, reviews: [],
  subskills: [
    { name: 'Tokens and context', level: 4, placed: true, gaps: [] },
    { name: 'Sampling', level: 1, placed: true, gaps: ['Expects the same answer every time at temperature 0'] },
    { name: 'Prompting', level: 2, placed: true, gaps: ['Can’t say when examples in a prompt are worth their tokens'] },
    { name: 'Context windows', level: 3, placed: true, gaps: [] },
  ],
}

const PILL = 'inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1 text-[13px] leading-snug'

function Session() {
  return (
    <div className="overflow-hidden rounded-[14px] border border-border bg-card text-[14px] leading-[1.6] text-ink shadow-[0_1px_1px_rgb(24_34_43/0.04),0_12px_32px_-16px_rgb(24_34_43/0.14)]">
      <div className="flex items-center justify-between gap-3 border-b border-border px-5 py-3 text-[12.5px] text-graphite">
        <span className="font-medium text-ink">LLM Fundamentals</span>
        <span>Learning</span>
      </div>
      <SkillMap view={VIEW} className="[&>button]:px-5 [&>ul]:px-5" />
      <div className="space-y-4 p-5 sm:p-6">
        <p className="font-serif text-[clamp(1.15rem,2vw,1.35rem)] leading-[1.4] font-[450] tracking-[-0.01em]">
          You set temperature to 0 and still get two different answers to the same prompt. What could explain that?
        </p>
        <div aria-hidden="true" className="flex flex-wrap gap-2">
          <span className={PILL}>I don’t know</span>
          <span className={PILL}><Lightbulb className="size-3.5 shrink-0 text-pine/70" />Hint</span>
          <span className={PILL}>Just tell me</span>
        </div>
        <div aria-hidden="true" className="rounded-[10px] border border-input px-3 py-2 text-graphite">Type your answer…</div>
      </div>
    </div>
  )
}

/** Learn (Beta): Socratic mastery of one chapter, shown with the real skill map. */
export function Learn() {
  return (
    <section id="learn" aria-labelledby="learn-heading" className="scroll-mt-20 border-y border-border bg-card py-24 md:py-32">
      <Container className="grid gap-14 md:grid-cols-12 md:gap-12">
        <div className="md:col-span-5">
          <Heading id="learn-heading">Learn a chapter until you can teach it.</Heading>
          <p className="mt-4 inline-flex rounded-full border border-pine/30 px-2.5 py-0.5 text-[13px] font-medium text-pine">Beta</p>
          <p className="mt-5 max-w-[46ch] text-[17px] leading-[1.6] text-graphite">
            Pick a chapter from your project. Learn splits it into a few parts, then teaches by asking: predict this,
            explain why, find the flaw. A skill map tracks each part from 0 to 5, and levels are earned over several
            answers, not one lucky guess.
          </p>
          <ol className="mt-10 space-y-6">
            {PHASES.map(([title, body], i) => (
              <li key={title} className="grid grid-cols-[1.75rem_1fr] gap-x-3">
                <span className="font-serif text-[20px] leading-[1.3] text-pine tabular-nums">{i + 1}</span>
                <div>
                  <p className="font-serif text-[20px] leading-[1.3] font-[450] tracking-[-0.01em] text-ink">{title}</p>
                  <p className="mt-1 max-w-[46ch] text-[16px] leading-[1.6] text-graphite">{body}</p>
                </div>
              </li>
            ))}
          </ol>
        </div>
        <div className="md:col-span-7 md:pt-2">
          <div className="md:sticky md:top-24"><Session /></div>
        </div>
      </Container>
    </section>
  )
}
