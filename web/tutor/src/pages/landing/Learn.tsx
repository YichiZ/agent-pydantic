import { Container, Heading } from './ui'

const PHASES = [
  ['Diagnostic', 'Three to five questions, easy to hard, to see what you already know. No teaching yet.'],
  ['Skill map', 'The chapter split into skills, each from 0 to 5, so you can see where you stand and where to start.'],
  ['Teaching by asking', 'One question at a time: predict this, explain why, find the flaw. Miss one and the tutor asks a narrower question before it explains.'],
  ['Final assessment', 'A question on every skill and one that ties them together, then a summary of where you were weakest.'],
] as const

// A picture of a session in progress, with the map as the tutor draws it.
const MAP = `Topic: LLM Fundamentals      overall: 50%
-----------------------------------------
Tokens and context   [████████░░]  4/5
Sampling             [██░░░░░░░░]  1/5  <-
Prompting            [████░░░░░░]  2/5
Context windows      [██████░░░░]  3/5
-----------------------------------------`

function Session() {
  return (
    <div className="overflow-hidden rounded-[14px] border border-border bg-card text-[14px] leading-[1.6] text-ink shadow-[0_1px_1px_rgb(24_34_43/0.04),0_12px_32px_-16px_rgb(24_34_43/0.14)]">
      <p className="border-b border-border px-5 py-3 text-[12.5px] font-medium">LLM Fundamentals</p>
      <div className="space-y-4 p-5 sm:p-6">
        <pre role="img" aria-label="Skill map: Tokens and context 4 of 5, Sampling 1 of 5, Prompting 2 of 5, Context windows 3 of 5"
          className="overflow-x-auto rounded-[10px] bg-ink/[0.04] p-3.5 font-mono text-[12px] leading-[1.55]">{MAP}</pre>
        <p className="text-graphite">Sampling is your biggest gap, so let’s start there.</p>
        <p className="font-serif text-[clamp(1.15rem,2vw,1.35rem)] leading-[1.4] font-[450] tracking-[-0.01em]">
          You set temperature to 0 and still get two different answers to the same prompt. What could explain that?
        </p>
        <div aria-hidden="true" className="rounded-[10px] border border-input px-3 py-2 text-graphite">Type your answer…</div>
      </div>
    </div>
  )
}

/** Learn (Beta): Socratic mastery of one chapter, as a picture of a session. */
export function Learn() {
  return (
    <section id="learn" aria-labelledby="learn-heading" className="scroll-mt-20 border-y border-border bg-card py-24 md:py-32">
      <Container className="grid gap-14 md:grid-cols-12 md:gap-12">
        <div className="md:col-span-5">
          <Heading id="learn-heading">Learn a chapter until you can teach it.</Heading>
          <p className="mt-4 inline-flex rounded-full border border-pine/30 px-2.5 py-0.5 text-[13px] font-medium text-pine">Beta</p>
          <p className="mt-5 max-w-[46ch] text-[17px] leading-[1.6] text-graphite">
            Pick a chapter from your project. The tutor reads it, finds out what you already know, then teaches the rest
            by asking. Levels are earned over several answers, not one lucky guess.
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
        <div className="min-w-0 md:col-span-7 md:pt-2">
          <div className="md:sticky md:top-24"><Session /></div>
        </div>
      </Container>
    </section>
  )
}
