import { Link } from '@/components/link'
import { PATHS } from '@/lib/route'
import { cn } from '@/lib/utils'

/** The mark: a page with two ruled lines, the second one highlighted. Same drawing as public/favicon.svg,
 * with its colours in both themes. */
export function BrandMark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 24 24" aria-hidden="true" className={cn('size-6', className)}>
      <rect x="2" y="2" width="20" height="20" rx="5" fill="#1E5A47" />
      <rect x="6" y="8" width="12" height="2" rx="1" fill="#F8F9F7" opacity="0.55" />
      <rect x="5.5" y="12.5" width="10" height="4" rx="1" fill="#F4D748" />
      <rect x="6" y="13.5" width="9" height="2" rx="1" fill="#1E5A47" />
    </svg>
  )
}

/** Mark plus wordmark, linking home. */
export function Brand({ className }: { className?: string }) {
  return (
    <Link to={PATHS.home} className={cn('inline-flex items-center gap-2 rounded-md text-ink', className)}>
      <BrandMark />
      <span className="font-serif text-[1.35rem] font-medium leading-none tracking-[-0.01em]">Tutor</span>
    </Link>
  )
}
