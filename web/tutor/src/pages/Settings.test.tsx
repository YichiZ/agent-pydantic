// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react'
import type { SupabaseClient } from '@supabase/supabase-js'
import { afterEach, expect, it } from 'vitest'
import type { DockPrefs } from '@/components/shell/DockedChat'
import { Settings } from './Settings'

afterEach(cleanup)

const show = (plan?: string) => render(
  <Settings dock={{ width: 400, startMinimized: false } as DockPrefs} sb={{} as SupabaseClient} email="a@b.co" plan={plan} onSignOut={() => {}} />)

it('tells free accounts about the 45-day rule, also while the plan is unknown', () => {
  show('free')
  expect(screen.getByText(/45 days/)).toBeTruthy()
  cleanup()
  show()
  expect(screen.getByText(/45 days/)).toBeTruthy()
})

it('leaves the rule out for premium, which is never deleted, and keeps Delete my account', () => {
  show('premium')
  expect(screen.queryByText(/45 days/)).toBeNull()
  expect(screen.getByRole('button', { name: 'Delete my account' })).toBeTruthy()
})
