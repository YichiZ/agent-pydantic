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

const space = (a: Allowance) => `(${mb(left(a))} of ${mb(a.max)} MB)`
export const noFileSpace = (a: Allowance) => `Not enough file storage left ${space(a)}. Remove a source to make room.`
export const noKbSpace = (a: Allowance) => `Not enough knowledge base space left ${space(a)}. Remove a source to make room.`

/** One chosen file and why it can't go (`error`) or might not be wanted (`warning`). */
export type Check = { file: File; error?: string; warning?: string }

/** The checks made before anything is sent, in order; each message names the limit hit. File storage is exact: the
 * chosen files are counted together, first come first served. The server enforces the same limits again. */
export function checkFiles(files: File[], sources: Source[], usage: Usage | null): Check[] {
  let filesFree = usage ? left(usage.file_bytes) : Infinity
  return files.map((file) => {
    if (!isPdf(file)) return { file, error: 'This isn\'t a PDF. Only PDF files can be added.' }
    if (file.size > FILE_MAX) return { file, error: 'This PDF is over 25 MB. Try splitting or compressing it.' }
    if (file.size === 0) return { file, error: 'This file is empty.' }
    if (usage && left(usage.kb_bytes) <= 0) return { file, error: noKbSpace(usage.kb_bytes) }
    if (usage && file.size > filesFree) {
      return { file, error: noFileSpace({ used: usage.file_bytes.max - filesFree, max: usage.file_bytes.max }) }
    }
    filesFree -= file.size
    const twin = sources.some((s) => s.kind === 'pdf' && s.name === file.name && s.byte_size === file.size)
    return twin ? { file, warning: 'A file with this name and size is already in this project.' } : { file }
  })
}

const REASONS: Record<string, (u: Usage | null) => string> = {
  too_big: (u) => `This is too big for the space you have left${u ? ` ${space(u.kb_bytes)}` : ''}. Remove a source to make room.`,
  no_text: () => 'No selectable text found (this PDF may be a scanned image)',
  no_storage: (u) => (u ? noFileSpace(u.file_bytes) : 'Not enough file storage left. Remove a source to make room.'),
  too_many_pages: () => 'This PDF has over 2,000 pages. Try splitting it.',
  unreadable: () => "This file couldn't be read as a PDF.",
  no_file: () => 'The uploaded file is missing. Delete this source and add the PDF again.',
  timeout: () => "Indexing didn't finish in time. Try again.",
  stuck: () => "The upload didn't finish. Delete this source and add the PDF again.",
}

/** The short reason a failed source shows (§3.5), from `meta.error`. */
export const failureReason = (s: Source, usage: Usage | null) =>
  (REASONS[s.meta?.error ?? ''] ?? (() => 'Indexing failed. Try again.'))(usage)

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

/** Add & Index (§3.4 step 3): insert and upload each file (`PARALLEL` at a time), then one `tutor-index` call for all
 * uploaded files. Every outcome is reported per file through `report`; this never throws. */
export async function addAndIndex(items: Upload[], deps: UploadDeps, report: (key: string, p: UploadPatch) => void) {
  const uploaded = new Map<string, string>()  // source id -> item key
  await runLimited(items, PARALLEL, async (it) => {
    if (it.sourceId) return void uploaded.set(it.sourceId, it.key)
    report(it.key, { phase: 'uploading' })
    try {
      const id = await uploadOne(deps, it.file)
      uploaded.set(id, it.key)
      report(it.key, { phase: 'indexing', sourceId: id })
    } catch (e) {
      report(it.key, { phase: 'failed', error: (e as Error).message })
    }
  })
  if (uploaded.size === 0) return
  try {
    const { skipped = [] } = await deps.index([...uploaded.keys()])
    const why = new Map(skipped.map((s) => [s.id, s.reason]))
    for (const [id, key] of uploaded) {
      report(key, why.has(id) ? { phase: 'failed', sourceId: id, error: `Not indexed: ${why.get(id)}` } : { phase: 'done', sourceId: id })
    }
  } catch (e) {
    for (const [id, key] of uploaded) {
      report(key, { phase: 'failed', sourceId: id, error: `Indexing didn't start: ${(e as Error).message}` })
    }
  }
}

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

/** Deletes the row (its passages and quiz history go with it), then its file. A file left behind is only logged: the
 * daily clean-up removes it. */
export async function deleteSource(sb: SupabaseClient, s: Source): Promise<void> {
  must(await tutor(sb).from('sources').delete().eq('id', s.id))
  if (!s.origin) return
  const { error } = await sb.storage.from(BUCKET).remove([s.origin])
  if (error) console.warn(`removing ${s.origin} failed: ${error.message}`)
}

/** A one-minute link that downloads the user's PDF under its name. */
export async function downloadUrl(sb: SupabaseClient, s: Source): Promise<string> {
  if (!s.origin) throw new Error('This source has no file')
  const { data, error } = await sb.storage.from(BUCKET).createSignedUrl(s.origin, 60, { download: s.name })
  if (error) throw new Error(oneLine(error.message))
  return data.signedUrl
}
