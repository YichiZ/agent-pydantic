import type { ReactNode } from 'react'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { cn } from '@/lib/utils'

/** A left drawer for small screens (the menu, the thread list); Radix gives it focus trap, Escape and focus return. */
export function Drawer({ open, onOpenChange, title, children, className }: {
  open: boolean; onOpenChange: (open: boolean) => void; title: string; children: ReactNode; className?: string
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent showCloseButton={false} aria-describedby={undefined}
        className={cn('top-0 left-0 h-dvh w-80 max-w-[85vw] translate-x-0 translate-y-0 grid-cols-[minmax(0,1fr)] content-start',
          'overflow-y-auto rounded-none bg-paper p-0 ring-0 shadow-xl sm:max-w-[85vw]',
          'duration-200 data-open:zoom-in-100 data-open:slide-in-from-left data-closed:zoom-out-100 data-closed:slide-out-to-left',
          className)}>
        <DialogTitle className="sr-only">{title}</DialogTitle>
        {children}
      </DialogContent>
    </Dialog>
  )
}
