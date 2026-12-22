import Markdown from 'react-markdown'
import type { Citation } from './api.ts'

type Props = {
  markdown: string
  citations: Citation[]
  active: number | null
  onCite: (index: number) => void
}

// react-markdown has no task lists without a plugin, and words are clearer than a bare [x].
const withChecklistWords = (markdown: string) =>
  markdown
    .replace(/^(\s*[-*] )\[x\] /gim, '$1**Included:** ')
    .replace(/^(\s*[-*] )\[ \] /gm, '$1**Missing:** ')

/**
 * The agent's summary. A fax can influence this text, so it is untrusted: raw HTML stays text, images are never
 * loaded, and the only links are the server's own citations.
 */
export function Summary({ markdown, citations, active, onCite }: Props) {
  const missing = citations.filter((citation) => !citation.found).length
  return (
    <div className="summary">
      {missing > 0 && (
        <p className="alert">
          <strong>
            {missing} of {citations.length} {citations.length === 1 ? 'quote' : 'quotes'} {missing === 1 ? 'was' : 'were'} not
            found on the page cited.
          </strong>{' '}
          Check the pages yourself before you act on this summary.
        </p>
      )}
      <Markdown
        components={{
          h1: 'h4',
          h2: 'h4',
          h3: 'h4',
          img: ({ alt }) => alt,
          a: ({ href, children }) => {
            const index = Number(/^#cite-(\d+)$/.exec(href ?? '')?.[1] ?? NaN)
            const citation = citations[index]
            if (!citation) return <>{children}</>
            return (
              <button
                type="button"
                className={citation.found ? 'cite' : 'cite missing'}
                aria-pressed={index === active}
                onClick={() => onCite(index)}
              >
                {/* The quote the server checked, not the link's own text, which could claim anything. */}
                <q>{citation.quote}</q>
                {citation.found ? (
                  <span className="hidden"> Show on page {citation.page}</span>
                ) : (
                  <strong> Not found on page {citation.page}</strong>
                )}
              </button>
            )
          },
        }}
      >
        {withChecklistWords(markdown)}
      </Markdown>
    </div>
  )
}
