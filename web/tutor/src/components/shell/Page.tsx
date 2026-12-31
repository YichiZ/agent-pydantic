import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

/** The page's name in serif, with an optional quiet tag; the same size and place on every page. */
export function PageTitle({ children, tag }: { children: string; tag?: string }) {
  return (
    <h1 className="flex flex-wrap items-center gap-x-3 font-serif text-[2rem] leading-tight font-medium tracking-[-0.01em] text-ink sm:text-[2.25rem]">
      {children}{' '}
      {tag && <span className="rounded-full border border-border px-2 py-px font-sans text-xs font-normal tracking-normal text-graphite">
        {tag}</span>}
    </h1>
  )
}

/** A section's name inside a page; `id` for the section's aria-labelledby. */
export function SectionTitle({ id, children }: { id: string; children: ReactNode }) {
  return <h2 id={id} className="font-serif text-xl leading-snug font-medium text-ink">{children}</h2>
}

/** A page beside the docked chat: a serif title, an optional standfirst, then the content, on a reading measure. */
export function Page({ title, tag, lede, children, className }: {
  title: string; tag?: string; lede?: ReactNode; children?: ReactNode; className?: string
}) {
  return (
    <div className={cn('mx-auto w-full max-w-3xl px-4 pt-7 pb-16 sm:px-8 sm:pt-12', className)}>
      <header className="mb-8">
        <PageTitle tag={tag}>{title}</PageTitle>
        {lede && <div className="mt-2 text-sm leading-relaxed text-graphite">{lede}</div>}
      </header>
      {children}
    </div>
  )
}
