// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import type { SupabaseClient } from '@supabase/supabase-js'
import { Dialog, DialogContent } from '@/components/ui/dialog'
import type { Usage } from '@/lib/limits'
import { NewProject } from './NewProjectDialog'

afterEach(cleanup)

const usage = (used: number, max: number | null): Usage => ({
  plan: max === null ? 'premium' : 'free', messages: { used: 0, max: 100, resets_on: '2027-01-01' },
  projects: { used, max, resets_on: '2027-01-01' },
  kb_bytes: { used: 0, max: 26_214_400 }, file_bytes: { used: 0, max: 26_214_400 }, templates: [],
})
const show = (u: Usage) => render(
  <Dialog open><DialogContent>
    <NewProject sb={{} as SupabaseClient} usage={u} templates={[]} onDone={() => {}} onCancel={() => {}} />
  </DialogContent></Dialog>)

it('lets a premium user create past the free limit', () => {
  show(usage(9, null))
  expect(screen.getByText('Unlimited new projects')).toBeTruthy()
  expect((screen.getByLabelText('Name') as HTMLInputElement).disabled).toBe(false)
})

it('stops a free user at the limit', () => {
  show(usage(2, 2))
  expect(screen.getByText("You've used all 2 new projects this month. More on January 1.")).toBeTruthy()
  expect((screen.getByLabelText('Name') as HTMLInputElement).disabled).toBe(true)
})
