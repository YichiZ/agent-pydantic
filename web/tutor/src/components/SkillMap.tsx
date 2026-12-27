import { useState } from 'react'
import { Check, ChevronDown } from 'lucide-react'
import { LEVELS, MAX_LEVEL, percent, phaseLabel, progress, type LearnView, type Subskill } from '@/lib/learn'
import { cn } from '@/lib/utils'
import { FOCUS } from '@/pages/landing/styles'

/** The chapter's skill map (§3.7.1): phase, overall progress to the goal, and each subskill as a five-step ladder.
 * `open`: starts expanded (desktop); on a phone it starts as one line above the input. */
export function SkillMap({ view, open: initial = true, className }: { view: LearnView; open?: boolean; className?: string }) {
  const [open, setOpen] = useState(initial)
  // During the diagnostic the gaps would give the next questions away.
  const showGaps = view.phase !== 'diagnostic' && view.phase !== 'mastered'
  const overall = progress(view.subskills, view.goal_level)
  return (
    <section aria-label="Skill map" className={cn('border-b border-border bg-paper/60', className)}>
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}
        className={cn('mx-auto flex h-11 w-full max-w-3xl items-center gap-3 px-4 text-left', FOCUS)}>
        <span className="shrink-0 text-sm font-medium text-ink">Skill map</span>
        <span className="min-w-0 truncate text-[13px] text-graphite">{phaseLabel(view)}</span>
        <span className="ml-auto flex shrink-0 items-center gap-2 text-[13px] text-graphite tabular-nums">
          <span aria-hidden="true" className="h-1.5 w-16 overflow-hidden rounded-full bg-ink/[0.08] sm:w-24">
            <span className="block h-full rounded-full bg-pine transition-[width] duration-500" style={{ width: percent(overall) }} />
          </span>
          <span><span className="sr-only">Overall </span>{percent(overall)}</span>
          <ChevronDown aria-hidden="true" className={cn('size-4 transition-transform', open && 'rotate-180')} />
        </span>
      </button>
      {open && (
        <ul className="mx-auto grid max-h-[40dvh] w-full max-w-3xl gap-y-1.5 overflow-y-auto px-4 pb-3.5">
          {view.subskills.map((s) => <Row key={s.name} skill={s} goal={view.goal_level} gaps={showGaps ? s.gaps : []} />)}
        </ul>
      )}
    </section>
  )
}

function Row({ skill: s, goal, gaps }: { skill: Subskill; goal: number; gaps: string[] }) {
  const label = s.placed ? `${s.name}: level ${s.level} of ${MAX_LEVEL}, ${LEVELS[s.level]}` : `${s.name}: not placed yet`
  const atGoal = s.placed && s.level >= goal
  return (
    <li>
      {/* An img, so its label is read as one line and the gaps below stay outside it. */}
      <div role="img" aria-label={label} title={label}
        className={cn('grid grid-cols-[minmax(0,1fr)_auto_2.75rem] items-center gap-x-3 text-[13px]',
          'sm:grid-cols-[minmax(0,13rem)_auto_2.75rem_minmax(0,1fr)]')}>
        <span className="truncate text-ink">{s.name}</span>
        {s.placed ? (
          <span aria-hidden="true" className="flex gap-[3px]">
            {Array.from({ length: MAX_LEVEL }, (_, i) => (
              // A step past the goal is outlined dashed: it's there to earn, not required.
              <span key={i} className={cn('h-2 w-5 rounded-[2px] sm:w-6', i < s.level ? 'bg-pine'
                : i < goal ? 'bg-ink/[0.09]' : 'border border-dashed border-ink/20')} />
            ))}
          </span>
        ) : <span className="text-right text-xs text-graphite italic">not placed</span>}
        <span aria-hidden="true" className={cn('flex items-center justify-end gap-1 tabular-nums',
          atGoal ? 'text-pine' : 'text-graphite')}>
          {s.placed ? `${s.level}/${MAX_LEVEL}` : '–'}{atGoal && <Check className="size-3.5" />}
        </span>
        <span aria-hidden="true" className="hidden truncate pl-1 text-xs text-graphite sm:block">
          {s.placed ? LEVELS[s.level] : ''}</span>
      </div>
      {gaps.length > 0 && (
        <ul aria-label={`Gaps in ${s.name}`}
          className="mt-0.5 mb-1 list-disc space-y-0.5 pl-4 text-xs leading-snug text-graphite wrap-anywhere">
          {gaps.map((g, i) => <li key={i}>{g}</li>)}
        </ul>
      )}
    </li>
  )
}
