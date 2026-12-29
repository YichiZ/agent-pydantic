import type { ReactNode } from 'react'
import { Dialog, DialogContent, DialogTitle } from '@/components/ui/dialog'
import { cn } from '@/lib/utils'

/** A drawer for small screens (the menu from the left, the chats from the right); Radix gives it focus trap, Escape and focus return. */
export function Drawer({ open, onOpenChange, title, children, className, side = 'left' }: {
  open: boolean; onOpenChange: (open: boolean) => void; title: string; children: ReactNode; className?: string
  side?: 'left' | 'right'
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent showCloseButton={false} aria-describedby={undefined}
        className={cn('top-0 h-dvh w-80 max-w-[85vw] translate-x-0 translate-y-0 grid-cols-[minmax(0,1fr)] content-start',
          'overflow-y-auto rounded-none bg-paper p-0 ring-0 shadow-xl sm:max-w-[85vw]',
          'duration-200 data-open:zoom-in-100 data-closed:zoom-out-100',
          side === 'left' ? 'left-0 data-open:slide-in-from-left data-closed:slide-out-to-left'
            : 'right-0 left-auto data-open:slide-in-from-right data-closed:slide-out-to-right',
          className)}>
        <DialogTitle className="sr-only">{title}</DialogTitle>
        {children}
      </DialogContent>
    </Dialog>
  )
}
