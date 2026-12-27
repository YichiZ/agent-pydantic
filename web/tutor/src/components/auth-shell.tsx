import type { ReactNode } from 'react'
import { Brand } from '@/components/brand'
import { CITE } from '@/pages/landing/styles'

/** Text link style for the auth pages: pine, underline on hover, a visible focus ring. */
export const authLinkClass =
  'rounded-sm font-medium text-pine underline-offset-4 outline-none hover:underline focus-visible:ring-3 focus-visible:ring-ring/50'

/** Page heading for an auth form: serif title and a one-line subtitle. */
export function AuthHeader({ title, subtitle }: { title: string; subtitle: string }) {
  return (
    <div className="flex flex-col gap-2">
      <h1 className="font-serif text-[2rem] font-medium leading-tight tracking-[-0.01em] text-ink">{title}</h1>
      <p className="text-sm text-graphite">{subtitle}</p>
    </div>
  )
}

/** The split layout of every signed-out page and of password recovery: ink story panel (desktop), paper form side. */
export function AuthShell({ children }: { children: ReactNode }) {
  return (
    <div className="flex min-h-svh bg-paper text-ink">
      <aside className="hidden w-[45%] flex-col justify-between gap-12 bg-panel p-12 text-panel-foreground lg:flex">
        <Brand className="text-panel-foreground" />
        <div className="flex max-w-md flex-col gap-10">
          <p className="font-serif text-[2.5rem] leading-[1.1] tracking-[-0.015em]">Every answer cites the page.</p>
          <Specimen />
        </div>
        <p className="text-sm text-panel-foreground/60">Study the books in your project, with a tutor that cites the page.</p>
      </aside>
      <main className="flex flex-1 flex-col px-4 py-6 sm:px-8">
        <Brand className="self-start lg:hidden" />
        <div className="flex flex-1 justify-center pt-10 pb-10 md:pt-[18vh]">
          <div className="w-full max-w-sm">{children}</div>
        </div>
      </main>
    </div>
  )
}

/** A small, still picture of the product: a cited answer and a quiz grade. Decorative only. */
function Specimen() {
  return (
    <div aria-hidden="true" className="flex flex-col gap-3 rounded-xl bg-paper p-5 text-sm text-ink shadow-sm">
      <p className="font-medium">When would I pick write-through over write-back?</p>
      <p className="leading-relaxed text-graphite">
        <mark className="rounded-sm bg-highlighter/70 px-0.5 text-ink">
          When you can’t afford to lose a write: each one reaches the store before it’s acknowledged.
        </mark>{' '}
        <span className={CITE} title="Interview Handbook › Caching › Write policies, p. 112">Interview Handbook, p. 112</span>
      </p>
      <div className="flex items-center justify-between border-t pt-3 text-xs">
        <span className="text-graphite">Quiz: write policies</span>
        <span className="flex items-baseline gap-2">
          <span className="font-serif text-base font-medium text-pine tabular-nums">2/2</span>
          <span className="font-medium text-pine">Got it</span>
        </span>
      </div>
    </div>
  )
}
