// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from '@testing-library/react'
import { afterEach, describe, expect, it, vi } from 'vitest'
import type { Session, SupabaseClient } from '@supabase/supabase-js'

vi.mock('@/lib/chats', async (load) => ({
  ...await load<typeof import('@/lib/chats')>(),
  ensureStarterProjects: vi.fn(),
  listProjects: vi.fn(),
}))
vi.mock('@/lib/projects', async (load) => ({
  ...await load<typeof import('@/lib/projects')>(),
  myUsage: vi.fn().mockRejectedValue(new Error('no usage in tests')),
}))
vi.mock('@/components/ChatPane', () => ({ ChatPane: ({ projectName }: { projectName?: string }) => <h2>Ask about {projectName}</h2> }))
vi.mock('@/lib/chat-state', () => ({
  useChatState: () => ({ chatId: null, select: () => {}, chats: [], active: null, refresh: async () => {}, error: '' }),
}))

import { Shell as Dashboard } from './Shell'
import { ensureStarterProjects, listProjects } from '@/lib/chats'

const sb = {} as SupabaseClient
const session = { user: { id: 'u', email: 'a@b.co' } } as Session
const SEEDED = { id: 'p1', name: 'Agentic system design' }

afterEach(() => { cleanup(); vi.unstubAllEnvs(); vi.restoreAllMocks(); localStorage.clear() })
vi.spyOn(console, 'warn').mockImplementation(() => {})

describe('Shell starter projects', () => {
  it('seeds before listing, so a new user lands on their seeded project', async () => {
    const order: string[] = []
    let seeded = false
    vi.mocked(ensureStarterProjects).mockImplementation(async () => { order.push('ensure'); seeded = true })
    vi.mocked(listProjects).mockImplementation(async () => { order.push('list'); return seeded ? [SEEDED] : [] })
    render(<Dashboard sb={sb} session={session} />)
    expect(await screen.findByRole('heading', { name: 'Ask about Agentic system design' })).toBeTruthy()
    expect(order).toEqual(['ensure', 'list'])
  })

  it('still lists projects when seeding fails, with a console warning', async () => {
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => {})
    vi.mocked(ensureStarterProjects).mockRejectedValue(new Error('boom'))
    vi.mocked(listProjects).mockResolvedValue([SEEDED])
    render(<Dashboard sb={sb} session={session} />)
    expect(await screen.findByRole('heading', { name: 'Ask about Agentic system design' })).toBeTruthy()
    expect(warn).toHaveBeenCalledWith(expect.stringContaining('boom'))
    expect(screen.queryByRole('alert')).toBeNull()
  })

  it('with no projects after seeding, says starter content is unavailable and links to the founder', async () => {
    vi.stubEnv('VITE_SUPPORT_EMAIL', 'support@example.com')
    vi.mocked(ensureStarterProjects).mockResolvedValue(undefined)
    vi.mocked(listProjects).mockResolvedValue([])
    render(<Dashboard sb={sb} session={session} />)
    expect(await screen.findByText('Starter content is temporarily unavailable. Try again later.')).toBeTruthy()
    const link = screen.getByRole('link', { name: 'Contact the founder' })
    const href = new URL(link.getAttribute('href')!)
    expect(href.protocol).toBe('mailto:')
    expect(href.pathname).toBe('support@example.com')
    expect(href.searchParams.get('subject')).toBe('Tutor: starter content unavailable')
    expect(href.searchParams.get('body')).toContain('a@b.co')
    expect(screen.queryByText(/The site owner adds projects/)).toBeNull()
  })

  it('hides the founder link when no support address is set', async () => {
    vi.stubEnv('VITE_SUPPORT_EMAIL', '')
    vi.mocked(ensureStarterProjects).mockResolvedValue(undefined)
    vi.mocked(listProjects).mockResolvedValue([])
    render(<Dashboard sb={sb} session={session} />)
    expect(await screen.findByText('Starter content is temporarily unavailable. Try again later.')).toBeTruthy()
    await waitFor(() => expect(screen.queryByRole('link', { name: 'Contact the founder' })).toBeNull())
  })
})
