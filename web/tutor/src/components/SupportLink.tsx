import { authLinkClass } from '@/components/auth-shell'
import { cn } from '@/lib/utils'

export const supportAddress = () => (import.meta.env.VITE_SUPPORT_EMAIL as string | undefined) || ''

/** The mailto link behind every "Contact the founder" (design doc §3.5): the user's email and page pre-filled. */
export function supportHref(subject: string, email: string): string {
  const body = `My account: ${email}\nPage: ${window.location.pathname}`
  const query = new URLSearchParams({ subject, body }).toString().replaceAll('+', '%20')
  return `mailto:${supportAddress()}?${query}`
}

/** Contact the founder by email; hidden when VITE_SUPPORT_EMAIL is unset. */
export function SupportLink({ subject, email, className }: { subject: string; email: string; className?: string }) {
  if (!supportAddress()) return null
  return <a href={supportHref(subject, email)} className={cn(authLinkClass, 'text-sm', className)}>Contact the founder</a>
}
