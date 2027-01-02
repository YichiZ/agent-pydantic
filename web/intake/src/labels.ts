import type { Job, Step } from './api.ts'

const DECISIONS = { ready: 'Ready', needs_review: 'Needs review', missing_docs: 'Missing documents' }
const STATUSES = {
  pending: 'Pending',
  in_progress: 'In progress',
  failed: 'Failed',
  cancelled: 'Cancelled',
  completed: 'No clear outcome', // completed, but the summary names no known outcome
}

export type Outcome = keyof typeof DECISIONS | keyof typeof STATUSES

export const outcomeOf = (job: Pick<Job, 'status' | 'decision'>): Outcome => (job.status === 'completed' && job.decision) || job.status

export const labelOf = (outcome: Outcome): string => ({ ...DECISIONS, ...STATUSES })[outcome]

/** How many referrals have each outcome. The three decisions are always listed, the rest only when there are any. */
export function totals(jobs: Job[]): { outcome: Outcome; count: number }[] {
  const outcomes = [...Object.keys(DECISIONS), ...Object.keys(STATUSES)] as Outcome[]
  return outcomes
    .map((outcome) => ({ outcome, count: jobs.filter((job) => outcomeOf(job) === outcome).length }))
    .filter(({ outcome, count }) => count > 0 || outcome in DECISIONS)
}

export const nameOf = (job: Pick<Job, 'title' | 'event_id'>): string => job.title ?? job.event_id

export const capitalized = (text: string): string => text.charAt(0).toUpperCase() + text.slice(1)

export const sourceOf = (job: Pick<Job, 'source'>): string => (job.source === 'fax' ? 'Fax' : 'Email')

/** A year is only written when it isn't the current one. */
export const unlessThisYear = (year: number) => (year === new Date().getFullYear() ? undefined : 'numeric')

/** The clinic's own clock time, so it matches the time printed on the fax. A UTC time is shown in local time. */
export function receivedAt(iso: string): string {
  const clinicOffset = /[+-](?!00:?00$)\d\d:?\d\d$/.test(iso)
  const date = new Date(clinicOffset ? `${iso.slice(0, 19)}Z` : iso)
  const year = clinicOffset ? date.getUTCFullYear() : date.getFullYear()
  return date.toLocaleString('en-US', {
    year: unlessThisYear(year),
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
    timeZone: clinicOffset ? 'UTC' : undefined,
  })
}

export const STEPS: Record<Step['step'], string> = {
  read: 'Read the fax',
  agent: 'Check the referral',
  finish: 'Save the result',
}

export const STEP_STATUSES: Record<Step['status'], { mark: string; label: string }> = {
  pending: { mark: '○', label: 'waiting' },
  in_progress: { mark: '…', label: 'working' },
  completed: { mark: '✓', label: 'done' },
  failed: { mark: '✗', label: 'failed' },
}

export const secondsOf = (seconds: number): string => (seconds < 1 ? 'under 1 s' : `${Math.round(seconds)} s`)

/** "12 min", "3 h 10 min" or "1 day 4 hours". */
export function lasting(seconds: number): string {
  const minutes = Math.max(0, Math.floor(seconds / 60))
  if (minutes < 1) return 'under 1 min'
  if (minutes < 60) return `${minutes} min`
  const hours = Math.floor(minutes / 60)
  if (hours < 24) return `${hours} h ${minutes % 60} min`
  const count = (number: number, unit: string) => `${number} ${unit}${number === 1 ? '' : 's'}`
  return `${count(Math.floor(hours / 24), 'day')}${hours % 24 ? ` ${count(hours % 24, 'hour')}` : ''}`
}

export const WAKING = 'The server is waking up. This can take about 20 seconds.'
