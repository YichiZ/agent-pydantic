import { describe, expect, it, vi } from 'vitest'
import type { Source } from './kb'
import type { Usage } from './limits'
import { addLinks, checkLinks, linkName, normalizeLink, type LinkDeps } from './links'
import type { UploadPatch } from './uploads'

const MB = 1_048_576
const usage = (kbUsed: number): Usage => ({
  plan: 'free', messages: { used: 0, max: 100 }, projects: { used: 0, max: 2 },
  kb_bytes: { used: kbUsed, max: 25 * MB }, file_bytes: { used: 0, max: 25 * MB }, templates: [],
})
const link = (origin: string): Source => ({
  id: 'l1', project_id: 'p', name: 'A page', kind: 'web', origin, status: 'ready', byte_size: 0, db_bytes: 0,
  hidden_at: null, meta: {}, template_source_id: null, created_at: '2026-12-01T00:00:00Z',
})

describe('checkLinks', () => {
  it('takes one https URL per line, skipping blank lines', () => {
    expect(checkLinks('  https://example.com/a  \n\nhttps://example.org/b\n', [], null)).toEqual([
      { url: 'https://example.com/a' }, { url: 'https://example.org/b' },
    ])
  })

  it('refuses what the server would refuse, per line', () => {
    const out = checkLinks([
      'example.com/a', 'http://example.com/a', 'https://example.com:8443/a', 'https://me:pw@example.com/a',
      'https://exa mple.com', `https://example.com/${'a'.repeat(2050)}`, 'ftp://x',
    ].join('\n'), [], null)
    expect(out.map((c) => c.error)).toEqual([
      "This doesn't look like a valid link.", 'Only https:// links can be added.',
      'Only links on the standard https port (443) can be added.',
      "Links with a user name or password can't be added.", "This doesn't look like a valid link.",
      'This link is too long.', 'Only https:// links can be added.',
    ])
  })

  it('flags a link listed twice or already in the project, comparing normalized URLs', () => {
    const out = checkLinks('https://Example.com/a/\nhttps://example.com/a#top\nhttps://example.com/b', [link('https://example.com/b/')], null)
    expect(out.map((c) => c.error)).toEqual([undefined, 'This link is listed twice.', 'This link is already in this project.'])
  })

  it('ignores starter lessons and PDFs when checking for duplicates', () => {
    expect(checkLinks('https://example.com/b', [{ ...link('https://example.com/b'), template_source_id: 't' }], null)[0].error)
      .toBeUndefined()
  })

  it('refuses every link when no knowledge base space is left', () => {
    expect(checkLinks('https://example.com/a', [], usage(25 * MB))[0].error)
      .toBe('Not enough knowledge base space left (0 of 25 MB). Remove a source to make room.')
  })
})

it('normalizeLink lowercases the host and drops the fragment and trailing slash', () => {
  expect(normalizeLink('https://WWW.Example.com/Path/?q=1#x')).toBe('https://www.example.com/Path/?q=1')
  expect(normalizeLink('https://example.com/a/')).toBe('https://example.com/a')
  expect(normalizeLink('https://example.com')).toBe('https://example.com')
})

it('linkName drops the scheme and trailing slash and keeps 200 characters', () => {
  expect(linkName('https://example.com/a/')).toBe('example.com/a')
  expect(linkName(`https://example.com/${'b'.repeat(300)}`)).toHaveLength(200)
})

describe('addLinks', () => {
  function deps(over: Partial<LinkDeps> = {}): LinkDeps {
    let n = 0
    return {
      insert: vi.fn(async () => `id${++n}`),
      index: vi.fn(async (ids: string[]) => ({ queued: ids, skipped: [] })),
      ...over,
    }
  }
  const run = async (items: { key: string; url: string; sourceId?: string }[], d: LinkDeps) => {
    const last: Record<string, UploadPatch> = {}
    await addLinks(items, d, (key, p) => { last[key] = p })
    return last
  }

  it('inserts each link, then indexes them in one call', async () => {
    const d = deps()
    const out = await run([{ key: 'a', url: 'https://example.com/a' }, { key: 'b', url: 'https://example.com/b' }], d)
    expect(d.insert).toHaveBeenCalledWith('https://example.com/a')
    expect(d.index).toHaveBeenCalledWith(['id1', 'id2'])
    expect(out).toEqual({ a: { phase: 'done', sourceId: 'id1' }, b: { phase: 'done', sourceId: 'id2' } })
  })

  it('a refused insert fails only that link', async () => {
    const d = deps({ insert: vi.fn(async (url: string) => { if (url.endsWith('a')) throw new Error('Only https links.'); return 'id9' }) })
    const out = await run([{ key: 'a', url: 'https://example.com/a' }, { key: 'b', url: 'https://example.com/b' }], d)
    expect(out.a).toEqual({ phase: 'failed', error: 'Only https links.' })
    expect(d.index).toHaveBeenCalledWith(['id9'])
  })

  it('Try again on an inserted link only re-indexes it', async () => {
    const d = deps()
    await run([{ key: 'a', url: 'https://example.com/a', sourceId: 'kept' }], d)
    expect(d.insert).not.toHaveBeenCalled()
    expect(d.index).toHaveBeenCalledWith(['kept'])
  })
})
