import type { SupabaseClient } from '@supabase/supabase-js'
import { HINT_TEXT, listMessages, oneLine, type Message } from './chats'

/** Learn mode (design doc §3.7, §5.9): one chapter mastered through questions, tracked on a skill map. */
export type Phase = 'diagnostic' | 'learning' | 'final' | 'mastered'
export type Goal = 4 | 5
/** `gaps`: the specific ideas the learner is still missing, in plain text. */
export type Subskill = { name: string; level: number; placed: boolean; gaps: string[] }
export type NextAction = 'start' | 'answer' | 'review' | null
/** What a Learn chat shows: the /turn reply's `learn`, or the same derived from `chats.learn` on open. */
export type LearnView = {
  phase: Phase; goal_level: Goal; subskills: Subskill[]; diagnostic_checks: number
  question_open: boolean; hint_used: boolean; next_action: NextAction
  /** Every graded answer so far, oldest first ('correct', 'partial', 'wrong'); a /turn reply has none, the reload does. */
  results: string[]
  /** One per finished round once written; like `results`, only the reload has them. */
  reviews: RoundReview[]
}
/** A question of a finished round: `raised`, the review found a partial answer complete after all. */
export type Grade = 'correct' | 'partial' | 'wrong'
export type ReviewItem = { question: string; reply: string; result: Grade; answer: string; missing: string; raised: boolean }
/** An answer in the history: `answer` is empty until its round is reviewed. `result` null: an opening answer, whose
 * grade waits for the end of the round, as in the chat. */
export type Answer = Omit<ReviewItem, 'result'> & { result: Grade | null }
export type RoundReview = { round: number; items: ReviewItem[] }
export type Chapter = {
  source_id: string; source: string; kind: 'pdf' | 'web'; collection: string | null; sort_order: number | null
  chapter: string | null; words: number
  session: null | { chat_id: string; phase: Phase; goal_level: Goal; subskills: Omit<Subskill, 'gaps'>[]; updated_at: string }
}

/** 0–5, what each level means (§3.7.1). */
export const LEVELS = ['unaware', 'heard of it', 'can follow along', 'can do with help', 'can do on their own', 'can teach it']
export const MAX_LEVEL = 5
/** Questions in a round. The first round is the opening, before any teaching (learn.py DIAGNOSTIC_QUESTIONS). */
export const ROUND = 10
export const GRADES: Record<Grade, { label: string; dot: string; badge: string }> = {
  correct: { label: 'Right', dot: 'bg-pine', badge: 'border-pine/35 bg-pine/[0.06] text-pine' },
  partial: { label: 'Partly right', dot: 'bg-highlighter', badge: 'border-graphite/40 text-ink' },
  wrong: { label: 'Missed', dot: 'bg-red-pencil', badge: 'border-red-pencil/40 bg-red-pencil/[0.06] text-red-pencil' },
}
export const START_TEXT = "Let's begin."

const PHASES: readonly unknown[] = ['diagnostic', 'learning', 'final', 'mastered']
const isObject = (v: unknown): v is Record<string, unknown> => !!v && typeof v === 'object' && !Array.isArray(v)

function subskills(raw: unknown): Subskill[] {
  if (!Array.isArray(raw)) return []
  return raw.filter(isObject).map((s) => ({
    name: String(s.name ?? ''),
    level: Math.max(0, Math.min(MAX_LEVEL, Number(s.level) || 0)),
    placed: s.placed !== false,
    gaps: Array.isArray(s.gaps) ? s.gaps.filter((g): g is string => typeof g === 'string' && g.trim() !== '') : [],
  }))
}

function reviews(raw: unknown): RoundReview[] {
  if (!Array.isArray(raw)) return []
  return raw.filter(isObject).map((r) => ({
    round: Number(r.round) || 0,
    items: (Array.isArray(r.items) ? r.items.filter(isObject) : []).map((i) => ({
      question: String(i.question ?? ''), reply: String(i.reply ?? ''),
      result: i.result === 'correct' || i.result === 'partial' ? i.result : 'wrong',
      answer: String(i.answer ?? ''), missing: String(i.missing ?? ''), raised: i.raised === true,
    })),
  }))
}

/** A reply's `learn`, field by field; null for a plain chat or anything without a known phase. */
export function parseLearnView(raw: unknown): LearnView | null {
  if (!isObject(raw) || !PHASES.includes(raw.phase)) return null
  const next = ['start', 'answer', 'review'].includes(raw.next_action as string) ? raw.next_action as NextAction : null
  return {
    phase: raw.phase as Phase, goal_level: raw.goal_level === 5 ? 5 : 4, subskills: subskills(raw.subskills),
    diagnostic_checks: Number(raw.diagnostic_checks) || 0, question_open: raw.question_open === true,
    hint_used: raw.hint_used === true, next_action: next,
    results: Array.isArray(raw.results) ? raw.results.map(String) : [],
    reviews: reviews(raw.reviews),
  }
}

/** The view from a stored `chats.learn`, as the server derives it for /turn (learn-api contract). */
export function viewFromChat(learn: unknown, hasMessages: boolean): LearnView | null {
  if (!isObject(learn)) return null
  const checks = Array.isArray(learn.checks) ? learn.checks.filter(isObject) : []
  const phase = learn.phase
  const next: NextAction = !hasMessages ? 'start'
    : phase === 'mastered' && learn.review !== true ? 'review' : learn.question_open === true ? 'answer' : null
  return parseLearnView({
    ...learn, diagnostic_checks: checks.filter((c) => c.kind === 'diagnostic').length, next_action: next,
    results: checks.map((c) => c.result),
  })
}

/** How far toward the goal: sum(min(level, goal)) / (n × goal), 0 to 1. */
export function progress(skills: Pick<Subskill, 'level'>[], goal: Goal): number {
  if (skills.length === 0) return 0
  return skills.reduce((sum, s) => sum + Math.min(s.level, goal), 0) / (skills.length * goal)
}

export const percent = (p: number) => `${Math.round(p * 100)}%`

export const phaseLabel = (phase: Phase) =>
  ({ diagnostic: 'Finding your gaps', learning: 'Closing your gaps', final: 'Final check', mastered: 'Mastered' })[phase]

/** Finished rounds of ten graded answers. */
export const roundCount = (results: string[]) => Math.floor(results.length / ROUND)

/** Where the learner is. `justFinished`: a round ended with the last answer. */
export function round(results: string[]): { number: number; done: number; justFinished: boolean } {
  const finished = roundCount(results), done = results.length % ROUND
  return { number: finished + 1, done, justFinished: finished > 0 && done === 0 }
}

export const chapterTitle = (c: Chapter) => c.chapter ?? c.source
export const chapterKey = (c: Chapter) => `${c.source_id}\u0000${c.chapter ?? ''}`
export const isMastered = (c: Chapter) => c.session?.phase === 'mastered'

/** Groups in list order: a book's chapters under its name, whole sources by collection, the user's own ones (no
 * collection) under "Added by you". */
export function groupChapters(rows: Chapter[]): { title: string; rows: Chapter[] }[] {
  const groups = new Map<string, Chapter[]>()
  for (const r of rows) {
    const title = r.chapter ? r.source : r.collection ?? 'Added by you'
    groups.set(title, [...(groups.get(title) ?? []), r])
  }
  return [...groups].map(([title, rows]) => ({ title, rows }))
}

/** The next chapter in list order after `current` that isn't mastered, wrapping around; null if none. */
export function nextChapter(rows: Chapter[], current: Chapter): Chapter | null {
  const i = rows.findIndex((r) => chapterKey(r) === chapterKey(current))
  const order = [...rows.slice(i + 1), ...rows.slice(0, Math.max(i, 0))]
  return order.find((r) => !isMastered(r)) ?? null
}

/** What to open next: the unfinished session used last, else the first chapter not started; null when neither. */
export function suggestChapter(rows: Chapter[]): Chapter | null {
  const open = rows.filter((r) => r.session && !isMastered(r))
    .toSorted((a, b) => b.session!.updated_at.localeCompare(a.session!.updated_at))
  return open[0] ?? rows.find((r) => !r.session) ?? null
}

type Result<T> = { data: T | null; error: { message: string } | null }
function must<T>({ data, error }: Result<T>): T {
  if (error) throw new Error(oneLine(error.message))
  return data as T
}
const tutor = (sb: SupabaseClient) => sb.schema('tutor')

export async function listChapters(sb: SupabaseClient, projectId: string): Promise<Chapter[]> {
  return must(await tutor(sb).rpc('learn_chapters', { project: projectId })) ?? []
}

/** The chapter's session chat id; an existing session comes back as is (its goal kept). */
export async function startLearn(sb: SupabaseClient, sourceId: string, chapter: string | null, goal: Goal): Promise<string> {
  return must(await tutor(sb).rpc('start_learn_session', { source: sourceId, chapter, goal_level: goal }))
}

/** Every graded answer, oldest first: from its round's review, else from the conversation. Turn n is the n-th message
 * the learner sent; its question is the last paragraph of the reply before it, past any hint and worked example
 * (learn_review.py `asked`). */
export function answerHistory(learn: unknown, rows: Message[]): Answer[] {
  if (!isObject(learn) || !Array.isArray(learn.checks)) return []
  const reviewed = new Map(reviews(learn.reviews).map((r) => [r.round, r.items]))
  const sent = rows.flatMap((r, i) => (r.role === 'user' ? [i] : []))
  const checks = learn.checks.filter(isObject)
  return checks.map((c, i) => {
    const item = reviewed.get(Math.floor(i / ROUND) + 1)?.[i % ROUND]
    if (item) return item
    const turn = Number(c.turn) - 1
    let from = turn
    while (from > 1 && rows[sent[from - 1]]?.text === HINT_TEXT) from--
    const before = rows[(sent[from] ?? 0) - 1]?.text.replace(/```[\s\S]*?```/g, '\n\n').trim()
    const opening = c.kind === 'diagnostic' && i >= roundCount(checks.map(() => '')) * ROUND
    return {
      question: before?.split('\n\n').at(-1)?.trim() || 'Question not saved', reply: rows[sent[turn]]?.text ?? '',
      result: opening ? null : c.result === 'correct' || c.result === 'partial' ? c.result : 'wrong',
      answer: '', missing: '', raised: false,
    }
  })
}

export type LearnChat = { id: string; title: string; view: LearnView | null; answers: Answer[] }

/** A Learn chat as opened or reloaded: its row and whether it has messages yet. */
export async function getLearnChat(sb: SupabaseClient, chatId: string): Promise<LearnChat> {
  const [row, rows] = await Promise.all([
    tutor(sb).from('chats').select('id,title,kind,learn,turn_state,learn_source_id').eq('id', chatId).single()
      .then((r) => must(r as Result<{ id: string; title: string; learn: unknown }>)),
    listMessages(sb, chatId),
  ])
  return { id: row.id, title: row.title, view: viewFromChat(row.learn, rows.length > 0), answers: answerHistory(row.learn, rows) }
}
