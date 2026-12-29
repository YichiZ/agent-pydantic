// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react'
import { afterEach, expect, it } from 'vitest'
import type { Usage } from '@/lib/limits'
import { Profile } from './Profile'

afterEach(cleanup)

const usage = (plan: string, messagesMax: number | null, projectsMax: number | null, spaceMax: number | null): Usage => ({
  plan, messages: { used: 0, max: messagesMax, resets_on: '2027-01-01' },
  projects: { used: 3, max: projectsMax, resets_on: '2027-01-01' },
  kb_bytes: { used: 0, max: spaceMax }, file_bytes: { used: 0, max: spaceMax }, templates: [],
})
const show = (u: Usage) =>
  render(<Profile email="a@b.co" usage={u} usageError="" onSignOut={() => {}} signOutError="" />)

it('shows a premium plan with everything unlimited', () => {
  show(usage('premium', null, null, null))
  expect(screen.getByText('Premium')).toBeTruthy()
  expect(screen.getByText('Unlimited messages')).toBeTruthy()
  expect(screen.getByText('Unlimited new projects')).toBeTruthy()
  expect(screen.getByText('Unlimited space')).toBeTruthy()
  expect(screen.getByText('Files: unlimited')).toBeTruthy()
  expect(screen.queryByText(/Frees up|Resets/)).toBeNull()
  expect(screen.queryByText(/45 days/)).toBeNull()
  expect(screen.queryAllByTestId('allowance-bar')).toHaveLength(0)  // a full bar would mean nothing
  expect(document.body.innerHTML).not.toMatch(/NaN|null|Infinity/)
})

it('shows the free plan counting what is left', () => {
  show(usage('free', 100, 5, 26_214_400))
  expect(screen.getByText('Free')).toBeTruthy()
  expect(screen.getByText(/45 days/)).toBeTruthy()
  expect(screen.getByText('2 of 5 new projects left this month')).toBeTruthy()
  expect(screen.getAllByTestId('allowance-bar')).toHaveLength(4)
  expect(screen.getAllByText('Frees up when you remove a source')).toHaveLength(2)
})
