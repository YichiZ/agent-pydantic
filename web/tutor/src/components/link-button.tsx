import type { ComponentProps } from 'react'
import { cn } from '@/lib/utils'

/** A text link that switches auth views; a button because there is no router. */
export function LinkButton({ className, ...props }: ComponentProps<'button'>) {
  return <button type="button" className={cn('text-sm underline-offset-4 hover:underline', className)} {...props} />
}
