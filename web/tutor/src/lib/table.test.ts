import { expect, it } from 'vitest'
import { splitTables } from './table'

it('cuts a table out of the text around it, padding short rows', () => {
  expect(splitTables('Before\n\n| A | B |\n|---|:-:|\n| `x \\| y` | 2 |\n| 3 |\n\nAfter')).toEqual([
    'Before\n', { head: ['A', 'B'], rows: [['`x | y`', '2'], ['3', '']] }, '\nAfter',
  ])
})

it('leaves text, a pipe without a rule line, a heading rule and code blocks alone', () => {
  for (const text of ['a | b\nc | d', 'Heading\n---\ntext', '```\n| A | B |\n|---|---|\n| 1 | 2 |\n```']) {
    expect(splitTables(text)).toEqual([text])
  }
})
