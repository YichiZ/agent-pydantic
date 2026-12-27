import type { AgentAnswer, Mistake } from './api.ts'

/** A half-entered decision. */
export type Draft = {
  note: string
  agent: AgentAnswer | null
  /** Kept while another answer is chosen, but only sent with 'wrong'. */
  wrong: Mistake[]
  /** Undefined means the suggested date, '' that the user cleared it. */
  followUp?: string
  /** The run that `agent` and `wrong` are about. */
  run?: string
  /** The referral's name, for when it has left the queue. */
  name?: string
}

export const NO_DRAFT: Draft = { note: '', agent: null, wrong: [] }

/** What was entered, without an answer about an older run's summary. */
export const draftFor = (draft: Draft | undefined, run: string): Draft =>
  !draft || draft.run === run ? (draft ?? NO_DRAFT) : { ...draft, agent: null, wrong: [] }

const MAX_DAYS_AHEAD = 90
const SUGGESTED_DAYS_AHEAD = 3

/** The day by the clinic's calendar, as the server counts it, kept as midnight UTC so that a clock change can't move it. */
function daysAhead(days: number): Date {
  const day = new Date(new Date().toLocaleDateString('en-CA', { timeZone: 'America/New_York' })) // "2026-12-28"
  day.setUTCDate(day.getUTCDate() + days)
  return day
}
const plain = (day: Date) => day.toISOString().slice(0, 10)

export function followUpDates(): { min: string; max: string; suggested: string } {
  const weekday = daysAhead(SUGGESTED_DAYS_AHEAD).getUTCDay()
  const toMonday = weekday === 6 ? 2 : weekday === 0 ? 1 : 0
  return {
    min: plain(daysAhead(1)),
    max: plain(daysAhead(MAX_DAYS_AHEAD)),
    suggested: plain(daysAhead(SUGGESTED_DAYS_AHEAD + toMonday)),
  }
}
