import { useEffect, useState } from 'react'
import type { Review, Task } from './queue/api.ts'
import { apiUrl } from './site.ts'
import type { StaffApi } from './staffApi.ts'

export type Person = { id: string; name: string }
/** The person who is signed in. The server decides what each role may do; the page only leaves out what it would refuse. */
export type Me = Person & { role: 'employee' | 'manager' }

export type Job = {
  id: string
  event_id: string
  source: 'fax' | 'email'
  received_at: string
  status: 'pending' | 'in_progress' | 'completed' | 'failed' | 'cancelled'
  decision: 'ready' | 'needs_review' | 'missing_docs' | null
  title: string | null
  action: string | null
  error: string | null
}

/** `[x0, y0, x1, y1]` as fractions of the page image, origin top left. */
export type Box = [number, number, number, number]
export type Citation = { page: number; quote: string; found: boolean; boxes: Box[] }
export type Page = { page: number; text: string; image_url: string | null }

export type JobDetail = Job & {
  sender: { fax: string | null; email: string | null }
  recipient: string | null
  seconds: number | null
  cost_usd: number | null
  started_at: string | null
  markdown: string | null
  citations: Citation[]
  pages: Page[]
  /** Who holds or decided it, and where it is in the work queue. Missing for a run and in the local viewer. */
  review?: Review | null
  queue_state?: Task['state'] | null
}

export type Step = {
  step: 'read' | 'agent' | 'finish'
  status: 'pending' | 'in_progress' | 'completed' | 'failed'
  seconds: number | null
}

/** A new run of a referral. What the fax says is null until it has been read. */
export type Run = Omit<JobDetail, 'source' | 'received_at' | 'sender'> & {
  source: JobDetail['source'] | null
  received_at: string | null
  sender: JobDetail['sender'] | null
  steps: Step[]
}

export type Answer = {
  not_found: boolean
  paragraphs: {
    text: string
    cites: {
      job_id: string | null
      page: number | null
      quote: string | null
      boxes: Box[] | null
      patient_id: string | null
      label: string
    }[]
  }[]
}

/** The page on screen, and the quote marked on it: a number is one of the summary's citations, the rest are the chat's. */
export type Shown = { page: number; cite: number | Citation | null }

/** Its message can be shown to the visitor. No status means that nothing answered. */
export class RequestError extends Error {
  status?: number
  constructor(message: string, status?: number) {
    super(message)
    this.status = status
  }
}

const NO_FILES = "Can't reach the referral server. Check that it is running, then refresh."
export const NO_API = "Can't reach the server. Check your connection, then try again."

/** How long a request may take, and what to say when it takes longer. A server that is starting needs about 20 s. */
type Limit = { ms: number; late: string }
const TO_LOAD: Limit = { ms: 30_000, late: 'The server took too long to answer. Try again in a minute.' }
const TO_ACT: Limit = {
  ms: 30_000,
  late: 'The server took too long to answer. This may have been saved all the same, so refresh before you try again.',
}
/** The server itself gives up on an answer after 150 s, and may have to start first. */
export const TO_ANSWER: Limit = { ms: 180_000, late: 'The answer took too long. Ask again, or ask something simpler.' }

/** `AbortSignal.any`, which Safari has only since 17.4. */
function either(...signals: AbortSignal[]): AbortSignal {
  if (AbortSignal.any) return AbortSignal.any(signals)
  const both = new AbortController()
  for (const signal of signals) {
    if (signal.aborted) both.abort(signal.reason)
    signal.addEventListener('abort', () => both.abort(signal.reason), { once: true })
  }
  return both.signal
}

/** Without an answer, also a half one, it throws an error that has no status. */
export async function fetchInTime<T>(
  url: string,
  init: RequestInit,
  read: (response: Response) => Promise<T>,
  unreachable = NO_API,
  { ms, late } = TO_LOAD,
): Promise<T> {
  const clock = AbortSignal.timeout(ms)
  const signal = init.signal ? either(init.signal, clock) : clock
  try {
    return await read(await fetch(url, { ...init, signal }))
  } catch (error) {
    if (error instanceof RequestError) throw error
    throw new RequestError(clock.aborted ? late : unreachable)
  }
}

async function readJson<T>(response: Response): Promise<T> {
  const body = await response.json().catch((error: Error) => {
    if (error.name === 'SyntaxError') return null
    throw error
  })
  if (response.ok && body !== null) return body as T
  throw new RequestError(
    typeof body?.error === 'string' ? body.error : `The referral server didn't answer properly (${response.status}). Try again in a minute.`,
    response.status,
  )
}

export const getJson = <T>(url: string, init: RequestInit): Promise<T> => fetchInTime<T>(url, init, readJson, NO_FILES)

const STAYS_AWAKE_MS = 5 * 60_000 // Cloud Run may stop an idle server some minutes after its last request
let lastAnswer = -Infinity

export async function callApi<T>(path: string, init: RequestInit, limit = init.method === 'POST' ? TO_ACT : TO_LOAD): Promise<T> {
  try {
    const body = await fetchInTime<T>(`${apiUrl()}${path}`, init, readJson, NO_API, limit)
    lastAnswer = Date.now()
    return body
  } catch (error) {
    if (error instanceof RequestError && error.status) lastAnswer = Date.now()
    throw error
  }
}

/** Whether a request has waited so long that the server must be starting. */
export function useWaking(waiting: boolean): boolean {
  const [waking, setWaking] = useState(false)
  useEffect(() => {
    if (!waiting) return
    const timer = setTimeout(() => setWaking(Date.now() - lastAnswer > STAYS_AWAKE_MS), 3000)
    return () => {
      clearTimeout(timer)
      setWaking(false)
    }
  }, [waiting])
  return waking
}

type Loaded<T> = { data?: T; error?: string }

/**
 * Loads `url`, again whenever `reloads` changes. The result is stored with the URL it came from and returned only for
 * that URL, so one referral's data can never show under another. A failed reload keeps the data already on screen.
 * `load` must keep its identity. `patch` changes the data on screen until the next reload.
 */
export function useJson<T>(
  url: string | null,
  reloads: number,
  load: (url: string, init: RequestInit) => Promise<T> = getJson<T>,
): Loaded<T> & { loading: boolean; patch: (change: (data: T) => T) => void } {
  const [state, setState] = useState<{ url: string | null; reloads: number; result: Loaded<T> }>({
    url: null,
    reloads,
    result: {},
  })

  useEffect(() => {
    if (!url) return
    const controller = new AbortController()
    const settle = (next: Loaded<T>) => {
      if (controller.signal.aborted) return
      setState((previous) => ({
        url,
        reloads,
        result: previous.url === url ? { data: previous.result.data, ...next } : next,
      }))
    }
    load(url, { signal: controller.signal }).then(
      (data) => settle({ data }),
      (error: Error) => settle({ error: error.message }),
    )
    return () => controller.abort()
  }, [url, reloads, load])

  const patch = (change: (data: T) => T) =>
    setState((previous) => {
      const { data } = previous.result
      return previous.url === url && data ? { ...previous, result: { ...previous.result, data: change(data) } } : previous
    })
  const current = state.url === url
  return { ...(current ? state.result : {}), loading: url !== null && !(current && state.reloads === reloads), patch }
}

const POLL_MS = 1500
export const hasEnded = ({ status }: Pick<Job, 'status'>) => !['pending', 'in_progress'].includes(status)
// Google itself answers 429 while the only server is busy or starting.
const isPassing = ({ status }: RequestError) => status === undefined || status === 429 || status >= 500

const whyWaiting = ({ status }: RequestError) => {
  if (status === undefined) return "Can't reach the server. Reconnecting."
  return status === 429 ? 'The server is busy. Trying again.' : 'The server has a problem. Trying again.'
}

/** Follows a run until it ends, or until the page leaves it. `reloads` asks again after an error that stopped it. */
export function useRun(id: string | null, reloads: number, load?: StaffApi['load']) {
  const [state, setState] = useState<{ id: string | null; data?: Run; error?: string; reconnecting?: string }>({ id: null })

  useEffect(() => {
    if (!id || !load) return
    const controller = new AbortController()
    let timer: ReturnType<typeof setTimeout>
    const next = (update: Omit<typeof state, 'id'>) =>
      setState((previous) => ({ data: previous.id === id ? previous.data : undefined, ...update, id }))

    const poll = async (failures: number) => {
      try {
        const run = await load<Run>(`/api/runs/${id}`, { signal: controller.signal })
        if (controller.signal.aborted) return
        next({ data: run })
        if (!hasEnded(run)) timer = setTimeout(poll, POLL_MS, 0)
      } catch (error) {
        if (controller.signal.aborted) return
        if (!(error instanceof RequestError)) return next({ error: "The server's answer couldn't be read." })
        if (!isPassing(error)) return next({ error: error.message })
        next({ reconnecting: whyWaiting(error) })
        // Slower each time, up to 15 s, so a page left open doesn't keep hitting a server that is down.
        timer = setTimeout(poll, POLL_MS * Math.min(failures + 1, 10), failures + 1)
      }
    }
    void poll(0)
    return () => {
      controller.abort()
      clearTimeout(timer)
    }
  }, [id, reloads, load])

  const current = state.id === id ? state : { id }
  return { ...current, loading: id !== null && !current.data && !current.error }
}
