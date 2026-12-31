import { left, type Allowance } from '@/lib/limits'
import { cn } from '@/lib/utils'

/** How much of an allowance is left, red for the last tenth. Decoration for the text beside it; nothing to draw when
 * it is unlimited. */
export function AllowanceBar({ allowance: a }: { allowance: Allowance }) {
  if (a.max === null) return null
  const share = a.max > 0 ? left(a) / a.max : 0
  return (
    <span aria-hidden="true" data-testid="allowance-bar" className="block h-1 w-full overflow-hidden rounded-full bg-ink/[0.09]">
      <span className={cn('block h-full rounded-full', share <= 0.1 ? 'bg-red-pencil' : 'bg-pine')} style={{ width: `${share * 100}%` }} />
    </span>
  )
}
