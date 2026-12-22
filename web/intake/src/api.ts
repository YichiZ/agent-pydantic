import { useEffect, useState } from 'react'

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
}

async function getJson<T>(url: string, signal: AbortSignal): Promise<T> {
  let response: Response
  try {
    response = await fetch(url, { signal })
  } catch {
    throw new Error("Can't reach the referral server. Check that it is running, then refresh.")
  }
  const body = await response.json().catch(() => null)
  if (response.ok && body !== null) return body as T
  throw new Error(
    typeof body?.error === 'string' ? body.error : `The referral server didn't answer properly (${response.status}).`,
  )
}

type Loaded<T> = { data?: T; error?: string }

/**
 * Loads `url`, again whenever `reloads` changes. The result is stored with the URL it came from and returned only for
 * that URL, so one referral's data can never show under another. A failed reload keeps the data already on screen.
 */
export function useJson<T>(url: string | null, reloads: number): Loaded<T> & { loading: boolean } {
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
    getJson<T>(url, controller.signal).then(
      (data) => settle({ data }),
      (error: Error) => settle({ error: error.message }),
    )
    return () => controller.abort()
  }, [url, reloads])

  const current = state.url === url
  return { ...(current ? state.result : {}), loading: url !== null && !(current && state.reloads === reloads) }
}
