/** The four user limits and their one wording, always counting what is left (design doc §4.5.1 rules 4 and 5). */

export type Allowance = { used: number; max: number; resets_on?: string }
/** The projects allowance: max null is unlimited (premium). */
export type MaybeUnlimited = Omit<Allowance, 'max'> & { max: number | null }
export type Usage = {
  plan: string; messages: Allowance; projects: MaybeUnlimited; kb_bytes: Allowance; file_bytes: Allowance; templates: string[]
}
/** The 429 body of a request-time limit, without its `error: "limit"` tag. */
export type LimitHit = { limit: string; used: number; max: number; resets_on: string }

const MB = 1_048_576
const THINGS: Record<string, string> = { messages: 'messages', projects: 'new projects' }

export const left = ({ used, max }: MaybeUnlimited) => (max === null ? Infinity : Math.max(0, max - used))

/** Megabytes with at most one decimal: "25", "12.6". */
export const mb = (bytes: number) => String(Math.round(bytes / MB * 10) / 10)

/** A file or source size for a row: "2 KB" under a megabyte, else "1.4 MB". The limit lines keep `mb`. */
export function size(bytes: number): string {
  const kb = Math.round(bytes / 1024)
  return kb < 1024 ? `${bytes > 0 ? Math.max(1, kb) : 0} KB` : `${mb(bytes)} MB`
}

export const messagesLeft = (a: Allowance) => `${left(a)} of ${a.max} messages left this month`
export const projectsLeft = (a: MaybeUnlimited) =>
  a.max === null ? 'Unlimited new projects' : `${left(a)} of ${a.max} new projects left this month`
export const kbLeft = (a: Allowance) => `${mb(left(a))} of ${mb(a.max)} MB left`
export const filesLeft = (a: Allowance) => `Files: ${kbLeft(a)}`

/** "January 1": the UTC day a monthly allowance resets. */
export function resetDate(iso: string): string {
  const day = iso.length === 10 ? `${iso}T00:00:00Z` : iso
  return new Date(day).toLocaleDateString('en-US', { month: 'long', day: 'numeric', timeZone: 'UTC' })
}

const isNum = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v)

/** The limit a 429 reply names, or null for any other reply. */
export function parseLimit(status: number, body: unknown): LimitHit | null {
  if (status !== 429 || !body || typeof body !== 'object') return null
  const b = body as Record<string, unknown>
  if (b.error !== 'limit' || typeof b.limit !== 'string' || !isNum(b.used) || !isNum(b.max)
    || typeof b.resets_on !== 'string') return null
  return { limit: b.limit, used: b.used, max: b.max, resets_on: b.resets_on }
}

export const limitMessage = (hit: LimitHit) =>
  `You've used all ${hit.max} ${THINGS[hit.limit] ?? hit.limit} this month. More on ${resetDate(hit.resets_on)}.`

function allowance(raw: unknown, unlimitedOk = false): MaybeUnlimited | null {
  const r = raw as Record<string, unknown> | null
  if (!r || !isNum(r.used) || !(isNum(r.max) || (unlimitedOk && r.max === null))) return null
  const a = { used: r.used, max: r.max as number | null }
  return typeof r.resets_on === 'string' ? { ...a, resets_on: r.resets_on } : a
}

/** Reads `my_usage()`; a reply missing any limit throws. Only projects may be unlimited (max null). */
export function parseUsage(raw: unknown): Usage {
  const r = (raw ?? {}) as Record<string, unknown>
  const [messages, kb_bytes, file_bytes] = ['messages', 'kb_bytes', 'file_bytes'].map((k) => allowance(r[k]) as Allowance | null)
  const projects = allowance(r.projects, true)
  if (!messages || !projects || !kb_bytes || !file_bytes) throw new Error('usage reply is malformed')
  const templates = Array.isArray(r.templates) ? r.templates.filter((t): t is string => typeof t === 'string') : []
  return { plan: typeof r.plan === 'string' ? r.plan : 'free', messages, projects, kb_bytes, file_bytes, templates }
}
