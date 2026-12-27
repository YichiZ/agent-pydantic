import { QueryClient } from '@tanstack/react-query'
import type { Me } from '../api.ts'
import type { Mistake } from '../queue/api.ts'

export type Summary = {
  me: Me
  /** What there is to do now. `urgent` and `due` are parts of `todo`, and `taken` is what colleagues hold. */
  now: { todo: number; urgent: number; due: number; mine: number; taken: number; waiting: number; oldest: string | null }
  /** The last 7 × 24 hours. No median until there are 5 decisions. */
  week: { referrals: number; ready: number; needs_review: number; missing_docs: number; decided: number; median_seconds: number | null }
  /** Null for an employee. */
  team: null | {
    agent: { right: number; wrong: number; unsure: number; mistakes: { what: Mistake; count: number }[] }
    people: { id: string; name: string; taken: number; decided: number }[]
  }
}

/** Keeps nothing that isn't on screen, so signing out leaves no numbers behind. */
export const queries = new QueryClient({
  defaultOptions: {
    queries: {
      gcTime: 0,
      retry: false, // the next refresh is a minute away, and the page says what went wrong
      refetchInterval: 60_000, // not while the tab is hidden, but at once when it is shown again
      networkMode: 'always', // so that being offline is an error to show, not a silent wait
    },
  },
})
