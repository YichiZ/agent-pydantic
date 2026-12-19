import type { ComponentProps } from 'react'
import { cn } from 'cn'
import { DropdownMenu as Menu, Popover as Pop } from 'radix-ui'

/** The surface of every popover and menu: white paper, a hairline, a soft lift. */
const SURFACE = cn('z-50 min-w-48 rounded-xl border border-border bg-popover p-1 text-sm text-popover-foreground',
  'shadow-[0_1px_2px_rgb(24_34_43/0.06),0_12px_32px_-12px_rgb(24_34_43/0.25)] outline-none',
  'data-[state=open]:animate-in data-[state=open]:fade-in-0 data-[state=open]:zoom-in-95',
  'data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=closed]:zoom-out-95')

export const MENU_ITEM = cn('flex w-full cursor-default items-center gap-2 rounded-lg px-2.5 py-1.5 text-left text-sm text-ink',
  'outline-none select-none data-highlighted:bg-accent data-disabled:opacity-50 focus-visible:bg-accent',
  '[&_svg]:size-4 [&_svg]:shrink-0 [&_svg]:text-graphite')

export const DropdownMenu = Menu.Root
export const DropdownMenuTrigger = Menu.Trigger

export function DropdownMenuContent({ className, sideOffset = 4, ...props }: ComponentProps<typeof Menu.Content>) {
  return <Menu.Portal><Menu.Content sideOffset={sideOffset} className={cn(SURFACE, className)} {...props} /></Menu.Portal>
}

export function DropdownMenuItem({ className, ...props }: ComponentProps<typeof Menu.Item>) {
  return <Menu.Item className={cn(MENU_ITEM, className)} {...props} />
}

export function DropdownMenuLabel({ className, ...props }: ComponentProps<typeof Menu.Label>) {
  return <Menu.Label className={cn('px-2.5 pt-1.5 pb-1 text-xs font-medium text-graphite', className)} {...props} />
}

export function DropdownMenuSeparator({ className, ...props }: ComponentProps<typeof Menu.Separator>) {
  return <Menu.Separator className={cn('-mx-1 my-1 h-px bg-border', className)} {...props} />
}

export const Popover = Pop.Root
export const PopoverTrigger = Pop.Trigger
export const PopoverClose = Pop.Close

export function PopoverContent({ className, sideOffset = 6, ...props }: ComponentProps<typeof Pop.Content>) {
  return <Pop.Portal><Pop.Content sideOffset={sideOffset} className={cn(SURFACE, className)} {...props} /></Pop.Portal>
}
