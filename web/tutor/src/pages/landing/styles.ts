import type { CSSProperties } from 'react'
import { cn } from '@/lib/utils'

export const FOCUS = 'outline-none focus-visible:ring-2 focus-visible:ring-ring focus-visible:ring-offset-2 focus-visible:ring-offset-paper'

/** Pine button look for a link; `quiet` is the text-link sibling. */
export const CTA = cn(
  'inline-flex h-11 items-center justify-center rounded-[10px] bg-pine px-5 text-[15px] font-medium text-paper',
  'shadow-[inset_0_1px_0_rgb(255_255_255/0.12),0_1px_2px_rgb(24_34_43/0.18)] transition-colors hover:bg-[#184A3B] dark:hover:bg-pine/85',
  'active:translate-y-px', FOCUS,
)
export const QUIET = cn(
  'inline-flex h-11 items-center rounded-[10px] px-3 text-[15px] font-medium text-ink underline-offset-4',
  'decoration-border transition-colors hover:underline hover:decoration-graphite', FOCUS,
)

/** A citation chip, shared by the landing page and the auth panel. */
export const CITE = 'inline-block rounded-[4px] bg-highlighter/30 px-1.5 py-px text-[12.5px] leading-normal font-medium whitespace-nowrap text-ink/80'

/** Delay a CSS animation by `ms` (read by landing.css as --d). */
export const delay = (ms: number) => ({ '--d': `${ms}ms` }) as CSSProperties

