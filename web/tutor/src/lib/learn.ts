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
  /** Each round's grades without its second tries: the finished rounds, then the open one. Only the reload has them. */
  rounds: string[][]
  /** The open question is the second try at the one just missed; like `rounds`, only the reload knows. */
  second_try: boolean
  /** One per finished round once written; like `rounds`, only the reload has them. */
  reviews: RoundReview[]
}
/** A question of a finished round: `raised`, the review found a partial answer complete after all. */
export type Grade = 'correct' | 'partial' | 'wrong'
export type ReviewItem = { question: string; reply: string; result: Grade; answer: string; missing: string; raised: boolean }
/** An answer in the history: `answer` is empty until its round is reviewed, and stays so for a second try (`retry`). */
export type Answer = ReviewItem & { retry: boolean }
export type AnswerRound = { number: number; finished: boolean; answers: Answer[] }
export type RoundReview = { round: number; items: ReviewItem[] }
export type Chapter = {
  source_id: string; source: string; kind: 'pdf' | 'web'; collection: string | null; sort_order: number | null
  chapter: string | null; words: number
  session: null | { chat_id: string; phase: Phase; goal_level: Goal; subskills: Omit<Subskill, 'gaps'>[]; updated_at: string }
}

/** 0–5, what each level means (§3.7.1). */
export const LEVELS = ['unaware', 'heard of it', 'can follow along', 'can do with help', 'can do on their own', 'can teach it']
export const MAX_LEVEL = 5
/** Questions in a new round (learn.py ROUND); a finished one can have more. The first round is the opening. */
export const ROUND = 5
/** What it was in sessions saved without `round_ends` (learn.py LEGACY_ROUND). */
const LEGACY_ROUND = 10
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
    rounds: [[]], second_try: false,
    reviews: reviews(raw.reviews),
  }
}

/** One item per check, cut into the finished rounds and then the open one (it may be empty). */
function cutRounds<T>(learn: Record<string, unknown>, items: T[]): T[][] {
  const ends = Array.isArray(learn.round_ends)
    ? learn.round_ends.filter((n): n is number => Number.isInteger(n) && n > 0 && n <= items.length)
    : Array.from({ length: Math.floor(items.length / LEGACY_ROUND) }, (_, i) => (i + 1) * LEGACY_ROUND)
  return [...ends, items.length].map((end, i) => items.slice(ends[i - 1] ?? 0, end))
}

/** The view from a stored `chats.learn`, as the server derives it for /turn (learn-api contract). */
export function viewFromChat(learn: unknown, hasMessages: boolean): LearnView | null {
  if (!isObject(learn)) return null
  const checks = Array.isArray(learn.checks) ? learn.checks.filter(isObject) : []
  const phase = learn.phase
  const next: NextAction = !hasMessages ? 'start'
    : phase === 'mastered' && learn.review !== true ? 'review' : learn.question_open === true ? 'answer' : null
  const view = parseLearnView({
    ...learn, diagnostic_checks: checks.filter((c) => c.kind === 'diagnostic').length, next_action: next,
  })
  return view && {
    ...view, second_try: checks.at(-1)?.retry_due === true,
    rounds: cutRounds(learn, checks).map((r) => r.filter((c) => c.retry !== true).map((c) => String(c.result))),
  }
}

/** How far toward the goal: sum(min(level, goal)) / (n × goal), 0 to 1. */
export function progress(skills: Pick<Subskill, 'level'>[], goal: Goal): number {
  if (skills.length === 0) return 0
  return skills.reduce((sum, s) => sum + Math.min(s.level, goal), 0) / (skills.length * goal)
}

export const percent = (p: number) => `${Math.round(p * 100)}%`

export const phaseLabel = (phase: Phase) =>
  ({ diagnostic: 'Finding your gaps', learning: 'Closing your gaps', final: 'Final check', mastered: 'Mastered' })[phase]

/** Where the learner is. `justFinished`: a round ended with the last answer. */
export function round({ rounds }: Pick<LearnView, 'rounds'>): { number: number; done: number; justFinished: boolean } {
  const done = rounds[rounds.length - 1].length
  return { number: rounds.length, done, justFinished: rounds.length > 1 && done === 0 }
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

/** Every graded answer by round, oldest first: from the round's review, else (as every second try) from the conversation.
 * Turn n is the n-th message the learner sent; its question is the last paragraph of the reply before it, past any hint
 * and worked example (learn_review.py `asked`). */
export function answerHistory(learn: unknown, rows: Message[]): AnswerRound[] {
  if (!isObject(learn) || !Array.isArray(learn.checks)) return []
  const reviewed = new Map(reviews(learn.reviews).map((r) => [r.round, r.items]))
  const sent = rows.flatMap((r, i) => (r.role === 'user' ? [i] : []))
  const said = (c: Record<string, unknown>): Answer => {
    const turn = Number(c.turn) - 1
    let from = turn
    while (from > 1 && rows[sent[from - 1]]?.text === HINT_TEXT) from--
    const before = rows[(sent[from] ?? 0) - 1]?.text.replace(/```[\s\S]*?```/g, '\n\n').trim()
    return {
      question: before?.split('\n\n').at(-1)?.trim() || 'Question not saved', reply: rows[sent[turn]]?.text ?? '',
      result: c.result === 'correct' || c.result === 'partial' ? c.result : 'wrong',
      answer: '', missing: '', raised: false, retry: c.retry === true,
    }
  }
  const rounds = cutRounds(learn, learn.checks.filter(isObject))
  return rounds.map((checks, i) => {
    const items = reviewed.get(i + 1) ?? []
    const answers = checks.map((c, k) => {
      const item = c.retry === true ? undefined : items[checks.slice(0, k).filter((x) => x.retry !== true).length]
      return item ? { ...item, retry: false } : said(c)
    })
    return { number: i + 1, finished: i < rounds.length - 1, answers }
  }).filter((r) => r.answers.length > 0)
}

export type LearnChat = { id: string; title: string; view: LearnView | null; answers: AnswerRound[] }

/** A Learn chat as opened or reloaded: its row and whether it has messages yet. */
export async function getLearnChat(sb: SupabaseClient, chatId: string): Promise<LearnChat> {
  const [row, rows] = await Promise.all([
    tutor(sb).from('chats').select('id,title,kind,learn,turn_state,learn_source_id').eq('id', chatId).single()
      .then((r) => must(r as Result<{ id: string; title: string; learn: unknown }>)),
    listMessages(sb, chatId),
  ])
  return { id: row.id, title: row.title, view: viewFromChat(row.learn, rows.length > 0), answers: answerHistory(row.learn, rows) }
}
