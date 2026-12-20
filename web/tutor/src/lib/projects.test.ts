import { describe, expect, it } from 'vitest'
import type { SupabaseClient } from '@supabase/supabase-js'
import { checkName, createProject, deleteProject, deleteSummary, templateName } from './projects'

/** A client whose every rpc answers `data`. */
const rpcAnswers = (data: unknown) => ({ schema: () => ({ rpc: async () => ({ data, error: null }) }) }) as unknown as SupabaseClient

describe('projects', () => {
  it('checks a project name is 1 to 80 characters', () => {
    expect(checkName('  Caching  ')).toBe('Caching')
    expect(() => checkName('   ')).toThrow('Name is empty')
    expect(checkName('x'.repeat(80))).toHaveLength(80)
    expect(() => checkName('x'.repeat(81))).toThrow('longer than 80')
  })

  it('names what a delete takes', () => {
    expect(deleteSummary({ chats: 4, sources: 13 })).toBe('Deletes 4 chats, 13 sources and quiz history.')
    expect(deleteSummary({ chats: 1, sources: 1 })).toBe('Deletes 1 chat, 1 source and quiz history.')
  })

  it('names templates by slug', () => {
    expect(templateName('ai-engineering')).toBe('AI Engineering')
    expect(templateName('data-systems')).toBe('Data Systems')
  })

  it('creates a project, or throws the limit message from a 200 limit reply', async () => {
    expect(await createProject(rpcAnswers({ id: 'p9' }), ' Databases ')).toBe('p9')
    await expect(createProject(rpcAnswers({ error: 'limit', limit: 'projects', used: 2, max: 2, resets_on: '2027-01-01' }), 'X'))
      .rejects.toThrow("You've used all 2 new projects this month. More on January 1.")
    await expect(createProject(rpcAnswers(null), 'X')).rejects.toThrow('malformed')
  })

  it('sends the project name as project_name', async () => {
    const calls: unknown[] = []
    const sb = { schema: () => ({ rpc: async (...a: unknown[]) => { calls.push(a); return { data: { id: 'p1' }, error: null } } }) }
    await createProject(sb as unknown as SupabaseClient, 'Physics')
    expect(calls).toEqual([['create_project', { project_name: 'Physics' }]])
  })

  it("deletes a project, then its own PDFs' files and links' snapshots", async () => {
    const log: string[] = []
    const query = (rows: unknown) => {
      const q = { select: () => q, eq: () => q, is: () => q, delete: () => { log.push('delete project'); return q },
        then: (ok: (r: unknown) => void) => ok({ data: rows, error: null }) }
      return q
    }
    const sb = {
      schema: () => ({ from: (t: string) => query(t === 'sources'
        ? [{ id: 's1', kind: 'pdf', origin: 'u/s1.pdf' }, { id: 's2', kind: 'pdf', origin: null }, { id: 's3', kind: 'web', origin: 'https://x.dev' }]
        : null) }),
      auth: { getSession: async () => ({ data: { session: { user: { id: 'u' } } } }) },
      storage: { from: () => ({ remove: async (paths: string[]) => { log.push(`remove ${paths.join(',')}`); return { error: null } } }) },
    }
    await deleteProject(sb as unknown as SupabaseClient, 'p1')
    expect(log).toEqual(['delete project', 'remove u/s1.pdf,u/s3.md'])
  })
})
