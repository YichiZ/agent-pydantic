import type { ReactNode } from 'react'
import { cn } from '@/lib/utils'

/** A page beside the docked chat: a serif title, an optional standfirst, then the content, on a reading measure. */
export function Page({ title, tag, lede, children, className }: {
  title: string; tag?: string; lede?: ReactNode; children?: ReactNode; className?: string
}) {
  return (
    <div className={cn('mx-auto w-full max-w-3xl px-4 pt-7 pb-16 sm:px-8 sm:pt-12', className)}>
      <header className="mb-8">
        <h1 className="flex flex-wrap items-baseline gap-x-3 font-serif text-[2rem] leading-tight font-medium tracking-[-0.01em] text-ink sm:text-[2.25rem]">
          {title}
          {tag && <span className="rounded-full border border-border px-2 py-px font-sans text-xs font-normal tracking-normal text-graphite">
            {tag}</span>}
        </h1>
        {lede && <div className="mt-2 text-sm leading-relaxed text-graphite">{lede}</div>}
      </header>
      {children}
    </div>
  )
}
