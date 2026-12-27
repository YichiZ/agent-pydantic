import { useState } from 'react'
import { BadgeCheck, ChevronsDown, ChevronsUp, Lightbulb, MoreHorizontal, RotateCcw, Undo2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog'
import { DropdownMenu, DropdownMenuContent, DropdownMenuItem, DropdownMenuSeparator, DropdownMenuTrigger } from '@/components/ui/menu'
import { ENTER, PILL, QUIET, type Outgoing } from '@/components/TurnActions'
import { HINT_TEXT } from '@/lib/chats'
import type { LearnView } from '@/lib/learn'
import type { LearnButton } from '@/lib/send'
import { cn } from '@/lib/utils'

type ShownButton = Exclude<LearnButton, 'round_review'>
/** What each button's turn shows while in flight (the server writes the stored message). */
const LEARN_TEXT: Record<ShownButton, string> = {
  idk: "I don't know.", hint: HINT_TEXT, just_tell_me: 'Just tell me.', harder: 'Make it harder.',
  easier: 'Make it easier.', review: 'Review this chapter.', start_over: 'Start over.',
}
const out = (button: ShownButton): Outgoing => ({ text: LEARN_TEXT[button], via: 'button', button })

/** Under an open Learn question (§3.7.1): I don't know, Hint, Just tell me, and ⋯ with Harder, Easier, Start over. */
export function LearnActions({ view, onSend }: { view: LearnView; onSend: (out: Outgoing) => void }) {
  const [confirm, setConfirm] = useState(false)
  if (!view.question_open) return null
  const hintOff = view.hint_used
  return (
    <div role="group" aria-label="Learn actions" className={cn('flex flex-wrap items-center gap-2', ENTER)}>
      <button type="button" className={PILL} onClick={() => onSend(out('idk'))}>I don't know</button>
      {/* aria-disabled, not disabled: it stays focusable and its title still explains why. */}
      <button type="button" aria-disabled={hintOff || undefined} title={hintOff ? 'Hint already used for this question' : undefined}
        onClick={() => { if (!hintOff) onSend(out('hint')) }}
        className={cn(PILL, hintOff && 'cursor-not-allowed opacity-50 hover:border-border hover:bg-white')}>
        <Lightbulb aria-hidden="true" className="size-3.5 shrink-0 text-pine/70" />Hint
      </button>
      <button type="button" className={PILL} onClick={() => onSend(out('just_tell_me'))}>Just tell me</button>
      <DropdownMenu>
        <DropdownMenuTrigger className={cn(QUIET, 'px-2.5 aria-expanded:text-ink')} aria-label="More Learn actions"
          title="More"><MoreHorizontal className="size-4" /></DropdownMenuTrigger>
        <DropdownMenuContent align="start" className="min-w-40">
          <DropdownMenuItem onSelect={() => onSend(out('harder'))}><ChevronsUp />Harder</DropdownMenuItem>
          <DropdownMenuItem onSelect={() => onSend(out('easier'))}><ChevronsDown />Easier</DropdownMenuItem>
          <DropdownMenuSeparator />
          <DropdownMenuItem onSelect={() => setConfirm(true)}><Undo2 />Start over…</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <Dialog open={confirm} onOpenChange={setConfirm}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Start this chapter over?</DialogTitle>
            <DialogDescription>The conversation and the skill map are cleared. This can't be undone.</DialogDescription>
          </DialogHeader>
          <DialogFooter>
            <Button type="button" variant="outline" onClick={() => setConfirm(false)}>Cancel</Button>
            <Button type="button" variant="destructive" onClick={() => { setConfirm(false); onSend(out('start_over')) }}>
              Start over</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>
    </div>
  )
}

/** In place of the input once the chapter is mastered: Review (a counted turn) or the next unmastered chapter. */
export function Mastered({ onSend, next }: { onSend: (out: Outgoing) => void; next: (() => void) | null }) {
  return (
    <div role="status" className="mx-auto w-full max-w-3xl p-4 pt-0">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3 rounded-2xl border border-pine/25 bg-pine/[0.04] px-4 py-3.5">
        <p className="flex min-w-0 flex-1 basis-56 items-start gap-2.5 text-[15px] text-ink">
          <BadgeCheck aria-hidden="true" className="mt-0.5 size-[18px] shrink-0 text-pine" />
          <span><span className="font-medium">Mastered.</span>{' '}
            <span className="text-graphite">Every part of this chapter is at your goal.</span></span>
        </p>
        <div className="flex flex-wrap gap-2">
          <Button type="button" variant="outline" className="bg-white" onClick={() => onSend(out('review'))}>
            <RotateCcw />Review this chapter</Button>
          {next && <Button type="button" onClick={next}>Next chapter</Button>}
        </div>
      </div>
    </div>
  )
}
