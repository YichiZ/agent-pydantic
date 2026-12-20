// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import type { Usage } from '@/lib/limits'
import { Profile } from './Profile'

afterEach(cleanup)

const usage = (plan: string, projectsMax: number | null): Usage => ({
  plan, messages: { used: 0, max: 100, resets_on: '2027-01-01' },
  projects: { used: 3, max: projectsMax, resets_on: '2027-01-01' },
  kb_bytes: { used: 0, max: 26_214_400 }, file_bytes: { used: 0, max: 26_214_400 }, templates: [],
})
const show = (u: Usage) =>
  render(<Profile email="a@b.co" usage={u} usageError="" onSignOut={() => {}} signOutError="" />)

it('shows a premium plan with unlimited new projects', () => {
  show(usage('premium', null))
  expect(screen.getByText('Premium')).toBeTruthy()
  expect(screen.getByText('Unlimited new projects')).toBeTruthy()
  expect(document.body.innerHTML).not.toMatch(/NaN|null/)
})

it('shows the free plan counting what is left', () => {
  show(usage('free', 5))
  expect(screen.getByText('Free')).toBeTruthy()
  expect(screen.getByText('2 of 5 new projects left this month')).toBeTruthy()
})
