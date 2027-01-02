/** A worked example the Learn tutor used to write in a ```example block; older sessions still hold them. */
export type Example = { title: string; situation: string; steps: { who: string; what: string }[]; takeaway: string }

/** The block's parts; null when it isn't in the agreed shape (it then shows as plain text). */
export function parseExample(text: string): Example | null {
  const lines = text.split('\n').map((l) => l.trim()).filter(Boolean)
  const field = (name: string) => lines.find((l) => l.startsWith(`${name}:`))?.slice(name.length + 1).trim() ?? ''
  const steps = lines.flatMap((l) => {
    const m = /^\d+[.)]\s+(?:([^:]{1,40}):\s+)?(.+)$/.exec(l)
    return m ? [{ who: (m[1] ?? '').trim(), what: m[2] }] : []
  })
  if (steps.length < 2) return null
  return { title: field('Title'), situation: field('Case'), steps, takeaway: field('So') }
}
