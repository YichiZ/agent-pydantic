import { useEffect, useRef, useState } from 'react'
import type { Citation, Page, Shown } from './api.ts'
import { PageImage, PageText, type LoadImage } from './PageView.tsx'

type Props = {
  pages: Page[]
  citations: Citation[]
  /** A new object on every click, so clicking the same quote again scrolls back to it. */
  shown: Shown
  empty: string
  onPage: (page: number) => void
  loadImage?: LoadImage
}

function describe(citation: Citation, page: Page | undefined): string {
  if (!page || page.page !== citation.page) return `Not found: “${citation.quote}”. There is no page ${citation.page}.`
  if (!citation.found) return `Not found on page ${citation.page}: “${citation.quote}”`
  if (page.image_url && citation.boxes.length === 0)
    return `“${citation.quote}” is on page ${citation.page}, but its place can't be marked.`
  if (!page.image_url) return `“${citation.quote}” is on page ${citation.page}.`
  return `Showing “${citation.quote}” on page ${citation.page}`
}

export function FaxPane({ pages, citations, shown, empty, onPage, loadImage }: Props) {
  const { page, cite } = shown
  const [zoomed, setZoomed] = useState(false)
  const [ready, setReady] = useState<string | null>(null)
  const scroller = useRef<HTMLDivElement>(null)
  const current = pages.find((candidate) => candidate.page === page)
  const cited = typeof cite === 'number' ? citations[cite] : (cite ?? undefined)
  const onThisPage = cited?.page === page ? cited : undefined

  // Center the quote. Runs again once the image has loaded, because the boxes have no place before that.
  useEffect(() => {
    const view = scroller.current
    const mark = view?.querySelector('.box.active, mark')
    if (!view || !mark) return
    const outer = view.getBoundingClientRect()
    const inner = mark.getBoundingClientRect()
    // On a low screen the fax doesn't stay in view.
    if (outer.bottom <= 0 || outer.top >= window.innerHeight) view.scrollIntoView?.({ block: 'center', behavior: 'instant' })
    view.scrollTo({
      top: view.scrollTop + inner.top - outer.top - (outer.height - inner.height) / 2,
      left: view.scrollLeft + inner.left - outer.left - (outer.width - inner.width) / 2,
    })
  }, [shown, ready, zoomed])

  // On a phone the page buttons are one row that scrolls.
  const tabs = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const button = tabs.current?.querySelector<HTMLElement>('[aria-current]')
    if (tabs.current && button) tabs.current.scrollLeft = button.offsetLeft - (tabs.current.clientWidth - button.offsetWidth) / 2
  }, [page])

  return (
    <section className="fax" aria-label="Pages">
      <div className="toolbar">
        <div className="tabs" role="group" aria-label="Choose a page" ref={tabs}>
          {pages.map(({ page: number }) => (
            <button
              key={number}
              type="button"
              className="plain"
              aria-current={number === page ? 'page' : undefined}
              onClick={() => onPage(number)}
            >
              Page {number}
            </button>
          ))}
        </div>
        {current?.image_url && (
          <button type="button" className="plain" aria-pressed={zoomed} onClick={() => setZoomed(!zoomed)}>
            Enlarge
          </button>
        )}
      </div>
      <p className={cited && !cited.found ? 'showing missing' : 'showing'} role="status">
        {cited && describe(cited, current)}
      </p>
      <div className="scroller" ref={scroller} tabIndex={0} role="region" aria-label={`Page ${page} content`}>
        {!current && <p className="placeholder">{empty}</p>}
        {current?.image_url && (
          <PageImage
            key={current.image_url}
            page={current}
            citations={cited && !citations.includes(cited) ? [...citations, cited] : citations}
            active={onThisPage}
            zoomed={zoomed}
            loadImage={loadImage}
            onReady={() => setReady(current.image_url)}
          />
        )}
        {current && !current.image_url && (
          <PageText
            text={current.text}
            quote={onThisPage?.found ? onThisPage.quote : undefined}
            note="The page image is not available: the PDF was moved or changed after it was read. This is the text read from it."
          />
        )}
      </div>
    </section>
  )
}
