import { useEffect, useState } from 'react'
import type { Box, Citation, Page } from './api.ts'

const percent = (fraction: number) => `${+(fraction * 100).toFixed(3)}%`
const place = ([x0, y0, x1, y1]: Box) => ({
  left: percent(x0),
  top: percent(y0),
  width: percent(x1 - x0),
  height: percent(y1 - y0),
})

/** Fetches an image that a plain address can't show, because it needs the reader's sign-in. Keep its identity stable. */
export type LoadImage = (url: string, signal: AbortSignal) => Promise<Blob>

type ImageProps = {
  page: Page
  citations: Citation[]
  active?: Citation
  zoomed: boolean
  onReady: () => void
  loadImage?: LoadImage
}

/** The page image with every quote on it marked, the chosen one strongest. */
export function PageImage({ page, citations, active, zoomed, onReady, loadImage }: ImageProps) {
  const [state, setState] = useState<'loading' | 'ready' | 'failed'>('loading')
  const [fetched, setFetched] = useState<string | null>(null)
  const url = page.image_url!
  const failed = state === 'failed'
  useEffect(() => {
    if (!loadImage || failed) return
    const controller = new AbortController()
    let object: string | undefined
    loadImage(url, controller.signal).then(
      (blob) => {
        if (controller.signal.aborted) return
        object = URL.createObjectURL(blob)
        setFetched(object)
      },
      () => controller.signal.aborted || setState('failed'),
    )
    return () => {
      controller.abort()
      if (object) URL.revokeObjectURL(object)
      setFetched(null)
    }
  }, [loadImage, url, failed])
  const src = loadImage ? fetched : url
  if (failed) {
    return (
      <PageText
        text={page.text}
        quote={active?.found ? active.quote : undefined}
        note={`The image of page ${page.page} didn't load. This is the text read from it.`}
        onRetry={() => setState('loading')}
      />
    )
  }
  const boxes = citations
    .filter((citation) => citation.page === page.page)
    .flatMap((citation) => citation.boxes.map((box) => ({ box, isActive: citation === active })))
  return (
    <div className={`paper ${state}${zoomed ? ' zoomed' : ''}`}>
      {src && (
        <img
          src={src}
          alt={`Page ${page.page}`}
          onLoad={() => {
            setState('ready')
            onReady()
          }}
          onError={() => setState('failed')}
        />
      )}
      {state === 'ready' &&
        boxes.map(({ box, isActive }, index) => (
          <span key={index} className={isActive ? 'box active' : 'box'} style={place(box)} aria-hidden="true" />
        ))}
    </div>
  )
}

type TextProps = { text: string; quote?: string; note: string; onRetry?: () => void }

export function PageText({ text, quote, note, onRetry }: TextProps) {
  const [before, match, after] = split(text, quote)
  return (
    <div className="typed">
      <p className="note">
        {note}{' '}
        {onRetry && (
          <button
            type="button"
            className="plain"
            onClick={(event) => {
              event.currentTarget.closest<HTMLElement>('.scroller')?.focus() // the button goes away
              onRetry()
            }}
          >
            Try again
          </button>
        )}
      </p>
      <pre>
        {before}
        {match && <mark>{match}</mark>}
        {after}
      </pre>
    </div>
  )
}

/** Splits the text around the quote, ignoring case and line breaks as the server does when it looks for a quote. */
function split(text: string, quote = ''): [string, string, string] {
  const words = quote.split(/\s+/).filter(Boolean)
  if (words.length === 0) return [text, '', '']
  const pattern = words.map((word) => word.replace(/[.*+?^${}()|[\]\\/]/g, '\\$&')).join('\\s+')
  const match = new RegExp(`(?<![\\p{L}\\p{N}])${pattern}(?![\\p{L}\\p{N}])`, 'iu').exec(text)
  if (!match) return [text, '', '']
  return [text.slice(0, match.index), match[0], text.slice(match.index + match[0].length)]
}
