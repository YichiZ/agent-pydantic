import { CornerDownRight, Lightbulb } from 'lucide-react'
import { HINT_TEXT, type TurnState } from '@/lib/chats'
import type { QuizButton, TurnButton, Via } from '@/lib/send'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

/** A turn to send: `text` is what the user bubble shows while it's in flight (for a button, what the server writes). */
export type Outgoing = { text: string; via: Via; button?: TurnButton }

const QUIZ_BUTTONS: { id: QuizButton; label: string; text: string }[] = [
  { id: 'idk', label: "I don't know", text: "I don't know." },
  { id: 'hint', label: 'Hint', text: HINT_TEXT },
  { id: 'end_quiz', label: 'End quiz', text: 'End quiz.' },
]
const MAX_CHIPS = 3

/** The width of the conversation, and of what sits under it (the input, or the note in its place). */
export const COLUMN = 'mx-auto w-full max-w-[41rem] px-4 @2xl:px-6'

// Quiet pills; 40px tall on phones, 32px with a fine pointer's room.
export const PILL = cn('inline-flex min-h-10 max-w-full items-center gap-1.5 rounded-full border border-border bg-card px-3',
  'py-1.5 text-left text-[13px] leading-snug text-ink transition-colors sm:min-h-8 sm:py-1',
  'hover:border-pine/40 hover:bg-accent', FOCUS)
export const QUIET = cn('inline-flex min-h-10 items-center rounded-full px-3 text-[13px] text-graphite underline-offset-4',
  'decoration-border transition-colors hover:text-ink hover:underline sm:min-h-8', FOCUS)
export const ENTER = 'animate-in fade-in-0 duration-300 ease-out'

/** What the latest reply offers: follow-up chips, or the quiz buttons while a question is open. */
export function TurnActions({ state, onSend }: { state: TurnState; onSend: (out: Outgoing) => void }) {
  if (state.mode === 'quiz_question') return <QuizButtons hintUsed={state.hintUsed === true} onSend={onSend} />
  const chips = state.mode ? (state.suggestions ?? []).slice(0, MAX_CHIPS) : []
  if (chips.length === 0) return null
  return (
    <div role="group" aria-label="Suggested follow-ups" className={cn('flex flex-wrap gap-2', ENTER)}>
      {chips.map((s) => (
        <button key={s} type="button" className={PILL} onClick={() => onSend({ text: s, via: 'chip' })}>
          <CornerDownRight aria-hidden="true" className="size-3.5 shrink-0 text-pine/70" />{s}
        </button>
      ))}
    </div>
  )
}

function QuizButtons({ hintUsed, onSend }: { hintUsed: boolean; onSend: (out: Outgoing) => void }) {
  return (
    <div role="group" aria-label="Quiz actions" className={cn('flex flex-wrap items-center gap-2', ENTER)}>
      {QUIZ_BUTTONS.map(({ id, label, text }) => {
        // aria-disabled, not disabled: it stays focusable and its title still explains why.
        const off = id === 'hint' && hintUsed
        return (
          <button key={id} type="button" aria-disabled={off || undefined} title={off ? 'Hint already used' : undefined}
            onClick={() => { if (!off) onSend({ text, via: 'button', button: id }) }}
            className={id === 'end_quiz' ? QUIET
              : cn(PILL, off && 'cursor-not-allowed opacity-50 hover:border-border hover:bg-card')}>
            {id === 'hint' && <Lightbulb aria-hidden="true" className="size-3.5 shrink-0 text-pine/70" />}{label}
          </button>
        )
      })}
    </div>
  )
}

/** The line over an open quiz question: "Quiz" and its section, the section truncating with its full text in the title. */
export function QuizLabel({ section }: { section: string }) {
  return (
    <p className="flex min-w-0 items-baseline gap-2 text-[13px]">
      <span className="font-medium text-pine">Quiz</span>
      {section && <span className="min-w-0 truncate text-graphite" title={section}>{section}</span>}
    </p>
  )
}
