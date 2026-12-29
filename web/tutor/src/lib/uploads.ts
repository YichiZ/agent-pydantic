import type { SupabaseClient } from '@supabase/supabase-js'
import { oneLine } from './chats'
import type { Source } from './kb'
import { left, mb, type Allowance, type Usage } from './limits'
import { must } from './projects'
import { call } from './send'

/** User PDFs and the limits checked before upload (design doc §3.4, §4.4, §4.5.1). */
export const BUCKET = 'kb-files'
export const FILE_MAX = 26_214_400  // 25 MB, the bucket's limit
export const PARALLEL = 3
export const POLL_MS = 3000
export const SOURCE_NAME_MAX = 200

const tutor = (sb: SupabaseClient) => sb.schema('tutor')

export const isPdf = (f: File) => f.type === 'application/pdf' || /\.pdf$/i.test(f.name)

const space = (a: Allowance) => (a.max === null ? '' : ` (${mb(left(a))} of ${mb(a.max)} MB)`)
export const noFileSpace = (a: Allowance) => `Not enough file storage left${space(a)}. Remove a source to make room.`
export const noKbSpace = (a: Allowance) => `Not enough knowledge base space left${space(a)}. Remove a source to make room.`

/** One chosen file and why it can't go (`error`) or might not be wanted (`warning`). */
export type Check = { file: File; error?: string; warning?: string }

/** The checks made before anything is sent, in order; each message names the limit hit. File storage is exact: the
 * chosen files are counted together, first come first served. The server enforces the same limits again. */
export function checkFiles(files: File[], sources: Source[], usage: Usage | null): Check[] {
  let storage = usage?.file_bytes
  return files.map((file) => {
    if (!isPdf(file)) return { file, error: 'This isn\'t a PDF. Only PDF files can be added.' }
    if (file.size > FILE_MAX) return { file, error: 'This PDF is over 25 MB. Try splitting or compressing it.' }
    if (file.size === 0) return { file, error: 'This file is empty.' }
    if (usage && left(usage.kb_bytes) <= 0) return { file, error: noKbSpace(usage.kb_bytes) }
    if (storage && file.size > left(storage)) return { file, error: noFileSpace(storage) }
    if (storage) storage = { ...storage, used: storage.used + file.size }
    const twin = sources.some((s) => s.kind === 'pdf' && s.name === file.name && s.byte_size === file.size)
    return twin ? { file, warning: 'A file with this name and size is already in this project.' } : { file }
  })
}

/** With unlimited space, a space failure is from before the user's plan changed (or a file over 25 MB): Try again. */
const REASONS: Record<string, (u: Usage | null) => string> = {
  too_big: (u) => (u?.kb_bytes.max === null ? 'This was too big when it was last indexed. Try again. A PDF can be up to 25 MB.'
    : `This is too big for the space you have left${u ? space(u.kb_bytes) : ''}. Remove a source to make room.`),
  no_text: () => 'No selectable text found (this PDF may be a scanned image)',
  no_storage: (u) => (u?.file_bytes.max === null ? "There wasn't enough file storage when this was last indexed. Try again."
    : u ? noFileSpace(u.file_bytes) : 'Not enough file storage left. Remove a source to make room.'),
  too_many_pages: () => 'This PDF has over 2,000 pages. Try splitting it.',
  unreadable: () => "This file couldn't be read as a PDF.",
  no_file: () => 'The uploaded file is missing. Delete this source and add the PDF again.',
  timeout: () => "Indexing didn't finish in time. Try again.",
  stuck: () => "The upload didn't finish. Delete this source and add the PDF again.",
}
/** A link's own reasons (step 6), where they differ from a PDF's. */
const LINK_REASONS: Record<string, string> = {
  bad_url: "This doesn't look like a valid link.",
  not_https: 'Only https:// links can be added.',
  bad_port: 'Only links on the standard https port (443) can be added.',
  userinfo: "Links with a user name or password can't be added.",
  blocked_address: "This link isn't allowed (private address).",
  unresolvable: "Couldn't find that website.",
  unreachable: "Couldn't connect to the site.",
  too_many_redirects: 'The link redirects too many times.',
  bad_type: "This link isn't a web page or plain text.",
  page_too_big: 'The page is over 5 MB.',
  needs_login: "Couldn't read this page: it may need a login or JavaScript.",
  timeout: 'The site took too long to respond.',
  stuck: "Adding this link didn't finish. Try again.",
}

function linkReason(code: string): string | undefined {
  const http = /^http_(\d{3})$/.exec(code)
  return http ? `The page returned HTTP ${http[1]}` : LINK_REASONS[code]
}

/** The short reason a failed source shows (§3.5), from `meta.error`. A link whose Refresh failed still has its last
 * indexed copy in search, and says so. */
export function failureReason(s: Source, usage: Usage | null): string {
  const code = s.meta?.error ?? ''
  const why = (s.kind === 'web' && linkReason(code)) || (REASONS[code] ?? (() => 'Indexing failed. Try again.'))(usage)
  return s.kind === 'web' && s.meta?.indexed_at ? `${why.replace(/[^.]$/, '$&.')} The last copy is still searchable.` : why
}

/** Rows still on their way to Ready: the Knowledge Base polls while there are any. */
export const busyCount = (sources: Source[]) => sources.filter((s) => s.status === 'pending' || s.status === 'indexing').length

/** Runs `fn` over `items`, at most `limit` at a time. `fn` must not throw. */
export async function runLimited<T>(items: T[], limit: number, fn: (item: T) => Promise<void>): Promise<void> {
  let next = 0
  const worker = async () => { while (next < items.length) await fn(items[next++]) }
  await Promise.all(Array.from({ length: Math.min(limit, items.length) }, worker))
}

export type IndexReply = { queued: string[]; skipped: { id: string; reason: string }[] }
export type UploadDeps = {
  insert: (file: File) => Promise<{ id: string; origin: string }>
  upload: (path: string, file: File) => Promise<void>
  remove: (id: string) => Promise<void>
  index: (ids: string[]) => Promise<IndexReply>
}
/** A file on its way in. `sourceId` is set once its upload finished, so Try again only re-runs indexing. */
export type Upload = { key: string; file: File; sourceId?: string; error?: string }
export type UploadPatch = { phase: 'uploading' | 'indexing' | 'done' | 'failed'; sourceId?: string; error?: string }

/** Insert the row, upload its file to the path the database chose; a failed upload removes the row again. */
async function uploadOne(deps: UploadDeps, file: File): Promise<string> {
  const row = await deps.insert(file)
  try {
    await deps.upload(row.origin, file)
  } catch (e) {
    await deps.remove(row.id).catch((err: Error) => console.warn(`removing source ${row.id} failed: ${err.message}`))
    throw e
  }
  return row.id
}

/** Adds each item with `add` (`PARALLEL` at a time), then one `index` call for all added; an item with a `sourceId`
 * is only re-indexed. Every outcome is reported per item through `report`; this never throws. */
export async function addThenIndex<T extends { key: string; sourceId?: string }>(
  items: T[], add: (item: T) => Promise<string>, index: UploadDeps['index'], report: (key: string, p: UploadPatch) => void,
) {
  const added = new Map<string, string>()  // source id -> item key
  await runLimited(items, PARALLEL, async (it) => {
    if (it.sourceId) return void added.set(it.sourceId, it.key)
    report(it.key, { phase: 'uploading' })
    try {
      const id = await add(it)
      added.set(id, it.key)
      report(it.key, { phase: 'indexing', sourceId: id })
    } catch (e) {
      report(it.key, { phase: 'failed', error: (e as Error).message })
    }
  })
  if (added.size === 0) return
  try {
    const { skipped = [] } = await index([...added.keys()])
    const why = new Map(skipped.map((s) => [s.id, s.reason]))
    for (const [id, key] of added) {
      report(key, why.has(id) ? { phase: 'failed', sourceId: id, error: `Not indexed: ${why.get(id)}` } : { phase: 'done', sourceId: id })
    }
  } catch (e) {
    for (const [id, key] of added) {
      report(key, { phase: 'failed', sourceId: id, error: `Indexing didn't start: ${(e as Error).message}` })
    }
  }
}

/** Add & Index (§3.4 step 3) for PDFs: insert and upload each file, then index them all. */
export const addAndIndex = (items: Upload[], deps: UploadDeps, report: (key: string, p: UploadPatch) => void) =>
  addThenIndex(items, (it) => uploadOne(deps, it.file), deps.index, report)

export function uploadDeps(sb: SupabaseClient, projectId: string): UploadDeps {
  return {
    insert: async (file) => must(await tutor(sb).from('sources')
      .insert({ project_id: projectId, name: file.name, kind: 'pdf', origin: file.name, byte_size: file.size })
      .select('id, name, origin').single()) as { id: string; origin: string },
    upload: async (path, file) => {
      const { error } = await sb.storage.from(BUCKET).upload(path, file, { contentType: 'application/pdf', upsert: false })
      if (error) throw new Error(`The upload failed: ${oneLine(error.message)}`)
    },
    remove: async (id) => { must(await tutor(sb).from('sources').delete().eq('id', id)) },
    index: (ids) => indexSources(sb, ids),
  }
}

export const indexSources = (sb: SupabaseClient, ids: string[]) => call<IndexReply>(sb, 'tutor-index', { source_ids: ids })

export function checkSourceName(name: string): string {
  const clean = name.trim()
  if (!clean) throw new Error('Name is empty')
  if (clean.length > SOURCE_NAME_MAX) throw new Error(`Name is longer than ${SOURCE_NAME_MAX} characters`)
  return clean
}

export async function renameSource(sb: SupabaseClient, id: string, name: string): Promise<void> {
  const { error } = await tutor(sb).from('sources').update({ name: checkSourceName(name) }).eq('id', id)
  if (error?.code === '23505') throw new Error('A source with this name already exists in this project.')
  if (error) throw new Error(oneLine(error.message))
}

/** Where the source's file is in Storage: a PDF's stored path, a link's snapshot `{uid}/{id}.md` (§4.4). */
export function filePath(s: Source, uid: string): string | null {
  return s.kind === 'web' ? `${uid}/${s.id}.md` : s.origin
}

export async function userId(sb: SupabaseClient): Promise<string> {
  const { data } = await sb.auth.getSession()
  const id = data.session?.user.id
  if (!id) throw new Error('You are signed out. Sign in again.')
  return id
}

/** Deletes the row (its passages and quiz history go with it), then its file. A file left behind (or a link never
 * indexed, so with no snapshot) is only logged: the daily clean-up removes it. */
export async function deleteSource(sb: SupabaseClient, s: Source): Promise<void> {
  must(await tutor(sb).from('sources').delete().eq('id', s.id))
  const path = filePath(s, await userId(sb))
  if (!path) return
  const { error } = await sb.storage.from(BUCKET).remove([path])
  if (error) console.warn(`removing ${path} failed: ${error.message}`)
}

/** A one-minute link that downloads the user's PDF, or a link's Markdown snapshot, under its name. */
export async function downloadUrl(sb: SupabaseClient, s: Source): Promise<string> {
  const path = filePath(s, await userId(sb))
  if (!path) throw new Error('This source has no file')
  const name = s.kind === 'web' ? `${s.name}.md` : s.name
  const { data, error } = await sb.storage.from(BUCKET).createSignedUrl(path, 60, { download: name })
  if (error) throw new Error(oneLine(error.message))
  return data.signedUrl
}
