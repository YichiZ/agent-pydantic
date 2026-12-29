import { ChevronDown, CornerDownRight, Plus, ArrowUp } from 'lucide-react'
import { Cite } from './ui'
import { delay } from './styles'

// The one orchestrated moment on the page, played once by CSS: question, typing, answer word by word, citation,
// then the cited sentence gets highlighted on the source page. Total about 4s.
const ANSWER_A = 'Pick write-through when you can’t afford to lose a write. Every write goes to the cache and the backing store together, so a cache crash loses nothing.'
const ANSWER_B = 'You pay for that in write latency. Write-back is faster on write-heavy loads, but anything not yet flushed is lost if the cache fails.'
const wordsA = ANSWER_A.split(' ')
const wordsB = ANSWER_B.split(' ')
const STEP = 24
const ANSWER_AT = 1650
const T = {
  question: 250,
  typing: 800,
  answer: ANSWER_AT,
  cite: ANSWER_AT + wordsA.length * STEP + 80,
  sweep: ANSWER_AT + (wordsA.length + wordsB.length) * STEP + 250,
  chips: ANSWER_AT + (wordsA.length + wordsB.length) * STEP + 500,
}

const FOLLOW_UPS = ['Quiz me on write policies', 'When is write-back worth the risk?']

function Words({ words, start }: { words: string[]; start: number }) {
  return words.map((w, i) => (
    <span key={i} className="ld-word" style={delay(start + i * STEP)}>{w} </span>
  ))
}

const CHATS = ['Caching trade-offs', 'Consistent hashing', 'Quiz: chapter 4', 'Rate limiter design']

function ChatCard() {
  return (
    <div className="relative z-10 overflow-hidden rounded-[14px] border border-border bg-card text-[13.5px] leading-[1.55] text-ink shadow-[0_1px_1px_rgb(24_34_43/0.04),0_4px_10px_-2px_rgb(24_34_43/0.06),0_24px_48px_-16px_rgb(24_34_43/0.16)]">
      <div className="flex items-center justify-between border-b border-border px-3.5 py-2.5">
        <span className="inline-flex items-center gap-1.5 rounded-md border border-border px-2 py-1 font-medium">
          System design prep <ChevronDown className="size-3.5 text-graphite" />
        </span>
        <span className="inline-flex items-center gap-1 text-[12.5px] text-graphite">
          <Plus className="size-3.5" /> New chat
        </span>
      </div>
      <div className="flex">
        <div className="flex min-w-0 flex-1 flex-col gap-3 p-4 pb-10">
          <p className="ld-in ml-auto max-w-[85%] rounded-[12px] rounded-br-[4px] bg-secondary px-3 py-2" style={delay(T.question)}>
            When would I pick write-through over write-back caching?
          </p>
          <div className="relative">
            <span className="ld-typing absolute top-1 left-0 inline-flex gap-1" style={delay(T.typing)}>
              <span className="size-1.5 rounded-full bg-graphite" />
              <span className="size-1.5 rounded-full bg-graphite" />
              <span className="size-1.5 rounded-full bg-graphite" />
            </span>
            <p className="max-w-[60ch] font-serif text-[15px]">
              <Words words={wordsA} start={T.answer} />
              <Cite className="ld-in" style={delay(T.cite)} path="Interview Handbook › Caching › Write policies, p. 112">Write policies, p. 112</Cite>{' '}
              <Words words={wordsB} start={T.answer + wordsA.length * STEP} />
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {FOLLOW_UPS.map((f, i) => (
              <span key={f} className="ld-in inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-2.5 py-1 text-[12.5px]" style={delay(T.chips + i * 120)}>
                <CornerDownRight className="size-3 shrink-0 text-pine/70" />{f}
              </span>
            ))}
          </div>
          <div className="flex items-center justify-between rounded-[10px] border border-input px-3 py-2 text-graphite">
            <span className="truncate">Ask about System design prep</span>
            <span className="grid size-6 shrink-0 place-items-center rounded-md bg-secondary"><ArrowUp className="size-3.5" /></span>
          </div>
        </div>
        <ul className="hidden w-[164px] shrink-0 space-y-0.5 border-l border-border bg-paper/60 p-2 text-[12.5px] sm:block">
          {CHATS.map((c, i) => (
            <li key={c} className={i === 0 ? 'truncate rounded-md bg-accent px-2 py-1.5 font-medium' : 'truncate px-2 py-1.5 text-graphite'}>
              {c}
            </li>
          ))}
        </ul>
      </div>
    </div>
  )
}

function SourcePage() {
  return (
    <div className="relative z-20 -mt-3 mr-0 ml-auto w-[88%] rotate-[-1deg] rounded-[6px] border border-border bg-[#FFFEFB] dark:bg-popover px-5 pt-4 pb-5 font-serif text-[14px] leading-[1.6] text-ink/85 dark:text-ink shadow-[0_1px_2px_rgb(24_34_43/0.06),0_14px_30px_-12px_rgb(24_34_43/0.22)] sm:w-[72%] sm:px-6">
      <div className="mb-2 flex justify-between font-sans text-[11.5px] text-graphite">
        <span>Interview Handbook</span>
        <span className="tabular-nums">112</span>
      </div>
      <p className="mb-1.5 text-[16px] font-medium text-ink">Write policies</p>
      <p>
        <mark className="ld-mark ld-mark-play" style={delay(T.sweep)}>
          Write-through caching writes each update to the cache and the backing store at once, so a cache failure loses
          no acknowledged write.
        </mark>{' '}
        The cost is paid on every write, which waits for the slower store.
      </p>
    </div>
  )
}

/** The hero's product preview. Decorative motion is hidden from assistive tech; the label says what it shows. */
export function HeroDemo() {
  return (
    <div
      role="img"
      aria-label="Tutor answering “When would I pick write-through over write-back caching?” in the project System design prep, with a citation to Interview Handbook, Caching, Write policies, page 112, two suggested follow-up questions, and the cited sentence highlighted on that page."
      className="relative"
    >
      <ChatCard />
      <SourcePage />
    </div>
  )
}
