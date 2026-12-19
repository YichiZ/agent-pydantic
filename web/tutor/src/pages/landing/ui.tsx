import type { ComponentProps, CSSProperties, ReactNode } from 'react'
import { cn } from '@/lib/utils'
import { CITE } from './styles'

export function Container({ className, ...props }: ComponentProps<'div'>) {
  return <div className={cn('mx-auto w-full max-w-[1160px] px-4 sm:px-8', className)} {...props} />
}

/** A citation chip: the short form shows, the full section path is in the tooltip. */
export function Cite({ children, path, className, style }: { children: ReactNode; path: string; className?: string; style?: CSSProperties }) {
  return <span title={path} style={style} className={cn(CITE, className)}>{children}</span>
}

/** Section heading in the display serif. */
export function Heading({ id, children, className }: { id: string; children: ReactNode; className?: string }) {
  return (
    <h2
      id={id}
      className={cn(
        'font-serif text-[clamp(2rem,4.2vw,3.25rem)] leading-[1.06] font-[450] tracking-[-0.022em] text-ink text-balance',
        className,
      )}
    >
      {children}
    </h2>
  )
}
