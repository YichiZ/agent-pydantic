import { describe, expect, it, vi } from 'vitest'
import type { Source } from './kb'
import type { Usage } from './limits'
import { addAndIndex, busyCount, checkFiles, failureReason, filePath, runLimited, type UploadDeps, type UploadPatch } from './uploads'

const MB = 1_048_576
const pdf = (name: string, bytes: number, type = 'application/pdf') => new File([new Uint8Array(bytes)], name, { type })
const usage = (kbUsed: number, filesUsed: number): Usage => ({
  plan: 'free', messages: { used: 0, max: 100 }, projects: { used: 0, max: 2 },
  kb_bytes: { used: kbUsed, max: 25 * MB }, file_bytes: { used: filesUsed, max: 25 * MB }, templates: [],
})
const premium: Usage = {
  ...usage(0, 0), plan: 'premium', messages: { used: 0, max: null }, projects: { used: 0, max: null },
  kb_bytes: { used: 30 * MB, max: null }, file_bytes: { used: 30 * MB, max: null },
}
const source = (over: Partial<Source>): Source => ({
  id: 's1', project_id: 'p', name: 'a.pdf', kind: 'pdf', origin: 'u/s1.pdf', status: 'ready', byte_size: 10,
  db_bytes: 0, hidden_at: null, meta: {}, template_source_id: null, created_at: '2026-12-01T00:00:00Z', ...over,
})

describe('checkFiles', () => {
  it('refuses a non-PDF, an empty file and one over 25 MB, naming the limit', () => {
    const [txt, empty, big, ok] = checkFiles(
      [pdf('notes.txt', 5, 'text/plain'), pdf('e.pdf', 0), pdf('big.pdf', 25 * MB + 1), pdf('ok.PDF', 5, '')], [], null)
    expect(txt.error).toMatch(/isn't a PDF/)
    expect(empty.error).toBe('This file is empty.')
    expect(big.error).toBe('This PDF is over 25 MB. Try splitting or compressing it.')
    expect(ok).toEqual({ file: ok.file })
  })

  it('counts the chosen files together against the file storage left', () => {
    const out = checkFiles([pdf('a.pdf', 2 * MB), pdf('b.pdf', 2 * MB), pdf('c.pdf', 1 * MB)], [], usage(0, 22 * MB))
    expect(out.map((c) => c.error)).toEqual([
      undefined, 'Not enough file storage left (1 of 25 MB). Remove a source to make room.', undefined,
    ])
  })

  it('refuses every file when no knowledge base space is left', () => {
    expect(checkFiles([pdf('a.pdf', 5)], [], usage(25 * MB, 0))[0].error)
      .toBe('Not enough knowledge base space left (0 of 25 MB). Remove a source to make room.')
  })

  it('has no space limit on premium, but keeps the 25 MB file limit', () => {
    const out = checkFiles([pdf('a.pdf', 20 * MB), pdf('b.pdf', 20 * MB), pdf('big.pdf', 25 * MB + 1)], [], premium)
    expect(out.map((c) => c.error)).toEqual([
      undefined, undefined, 'This PDF is over 25 MB. Try splitting or compressing it.',
    ])
  })

  it('warns about the same name and size already in the project', () => {
    const [same, other] = checkFiles([pdf('a.pdf', 10), pdf('a.pdf', 11)], [source({})], usage(0, 0))
    expect(same.warning).toMatch(/already in this project/)
    expect(other.warning).toBeUndefined()
  })
})

describe('failureReason', () => {
  const failed = (error?: string) => source({ status: 'failed', meta: error ? { error } : {} })
  it('maps meta.error to its short reason, with the space left', () => {
    expect(failureReason(failed('too_big'), usage(Math.round(21.9 * MB), 0)))
      .toBe('This is too big for the space you have left (3.1 of 25 MB). Remove a source to make room.')
    expect(failureReason(failed('no_storage'), usage(0, 23 * MB)))
      .toBe('Not enough file storage left (2 of 25 MB). Remove a source to make room.')
    expect(failureReason(failed('no_text'), null)).toBe('No selectable text found (this PDF may be a scanned image)')
    expect(failureReason(failed('too_many_pages'), null)).toBe('This PDF has over 2,000 pages. Try splitting it.')
    expect(failureReason(failed('timeout'), null)).toBe("Indexing didn't finish in time. Try again.")
    expect(failureReason(failed('failed'), null)).toBe('Indexing failed. Try again.')
    expect(failureReason(failed(), null)).toBe('Indexing failed. Try again.')
  })

  it('asks a premium user to try again, not to free space, after an old space failure', () => {
    expect(failureReason(failed('too_big'), premium))
      .toBe('This was too big when it was last indexed. Try again. A PDF can be up to 25 MB.')
    expect(failureReason(failed('no_storage'), premium))
      .toBe("There wasn't enough file storage when this was last indexed. Try again.")
  })

  it('gives links their own reasons, and says when the last copy is still searchable', () => {
    const link = (error: string, indexed?: boolean) => source({
      kind: 'web', status: 'failed', meta: { error, ...(indexed && { indexed_at: '2026-12-01T00:00:00Z' }) },
    })
    expect(failureReason(link('needs_login'), null)).toBe("Couldn't read this page: it may need a login or JavaScript.")
    expect(failureReason(link('http_403'), null)).toBe('The page returned HTTP 403')
    expect(failureReason(link('blocked_address'), null)).toBe("This link isn't allowed (private address).")
    expect(failureReason(link('page_too_big'), null)).toBe('The page is over 5 MB.')
    expect(failureReason(link('timeout'), null)).toBe('The site took too long to respond.')
    expect(failureReason(link('stuck'), null)).toBe("Adding this link didn't finish. Try again.")
    expect(failureReason(link('no_storage'), usage(0, 23 * MB))).toMatch(/^Not enough file storage left/)
    expect(failureReason(link('unreachable', true), null))
      .toBe("Couldn't connect to the site. The last copy is still searchable.")
  })
})

describe('filePath', () => {
  it('is the stored path of a PDF and {uid}/{id}.md of a link', () => {
    expect(filePath(source({ origin: 'u/s1.pdf' }), 'u')).toBe('u/s1.pdf')
    expect(filePath(source({ kind: 'web', origin: 'https://example.com/a', id: 'l1' }), 'u')).toBe('u/l1.md')
    expect(filePath(source({ origin: null }), 'u')).toBeNull()
  })
})

it('busyCount counts pending and indexing rows', () => {
  expect(busyCount([source({ status: 'pending' }), source({ status: 'indexing' }), source({}), source({ status: 'failed' })])).toBe(2)
})

it('runLimited never runs more than the limit at once', async () => {
  let running = 0
  let peak = 0
  const done: number[] = []
  await runLimited([1, 2, 3, 4, 5, 6, 7], 3, async (n) => {
    peak = Math.max(peak, ++running)
    await new Promise((r) => setTimeout(r, 5))
    running--
    done.push(n)
  })
  expect(peak).toBe(3)
  expect(done.toSorted()).toEqual([1, 2, 3, 4, 5, 6, 7])
})

describe('addAndIndex', () => {
  function deps(over: Partial<UploadDeps> = {}): UploadDeps {
    let n = 0
    return {
      insert: vi.fn(async () => { n++; return { id: `id${n}`, origin: `u/id${n}.pdf` } }),
      upload: vi.fn(async () => {}),
      remove: vi.fn(async () => {}),
      index: vi.fn(async (ids: string[]) => ({ queued: ids, skipped: [] })),
      ...over,
    }
  }
  const run = async (items: { key: string; file: File; sourceId?: string }[], d: UploadDeps) => {
    const last: Record<string, UploadPatch> = {}
    await addAndIndex(items, d, (key, p) => { last[key] = p })
    return last
  }

  it('uploads to the stored path, then indexes all uploaded files in one call', async () => {
    const d = deps()
    const out = await run([{ key: 'a', file: pdf('a.pdf', 1) }, { key: 'b', file: pdf('b.pdf', 1) }], d)
    expect(d.upload).toHaveBeenCalledWith('u/id1.pdf', expect.any(File))
    expect(d.index).toHaveBeenCalledTimes(1)
    expect(d.index).toHaveBeenCalledWith(['id1', 'id2'])
    expect(out).toEqual({ a: { phase: 'done', sourceId: 'id1' }, b: { phase: 'done', sourceId: 'id2' } })
  })

  it('a failed upload removes its row and fails only that file', async () => {
    const d = deps({ upload: vi.fn(async (path: string) => { if (path === 'u/id1.pdf') throw new Error('The upload failed: 500') }) })
    const out = await run([{ key: 'a', file: pdf('a.pdf', 1) }, { key: 'b', file: pdf('b.pdf', 1) }], d)
    expect(d.remove).toHaveBeenCalledWith('id1')
    expect(out.a).toEqual({ phase: 'failed', error: 'The upload failed: 500' })
    expect(d.index).toHaveBeenCalledWith(['id2'])
  })

  it('a refused insert shows its message and uploads nothing', async () => {
    const d = deps({ insert: vi.fn(async () => { throw new Error('Not enough file storage left (2 of 25 MB).') }) })
    const out = await run([{ key: 'a', file: pdf('a.pdf', 1) }], d)
    expect(out.a).toEqual({ phase: 'failed', error: 'Not enough file storage left (2 of 25 MB).' })
    expect(d.upload).not.toHaveBeenCalled()
    expect(d.index).not.toHaveBeenCalled()
  })

  it('an uploaded file whose indexing failed is only re-indexed on Try again', async () => {
    const d = deps()
    const out = await run([{ key: 'a', file: pdf('a.pdf', 1), sourceId: 'kept' }], d)
    expect(d.insert).not.toHaveBeenCalled()
    expect(d.index).toHaveBeenCalledWith(['kept'])
    expect(out.a).toEqual({ phase: 'done', sourceId: 'kept' })
  })

  it('reports a failed or skipping index call per file, keeping the source id', async () => {
    const down = await run([{ key: 'a', file: pdf('a.pdf', 1) }], deps({ index: vi.fn(async () => { throw new Error('HTTP 503') }) }))
    expect(down.a).toEqual({ phase: 'failed', sourceId: 'id1', error: "Indexing didn't start: HTTP 503" })
    const skip = await run([{ key: 'a', file: pdf('a.pdf', 1) }],
      deps({ index: vi.fn(async () => ({ queued: [], skipped: [{ id: 'id1', reason: 'uploads are paused' }] })) }))
    expect(skip.a).toEqual({ phase: 'failed', sourceId: 'id1', error: 'Not indexed: uploads are paused' })
  })
})

it('ends a link reason with a full stop before the last-copy note', () => {
  expect(failureReason(source({ kind: 'web', status: 'failed', meta: { error: 'http_503', indexed_at: '2026-12-01T00:00:00Z' } }), null))
    .toBe('The page returned HTTP 503. The last copy is still searchable.')
})
