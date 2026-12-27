import { describe, expect, it } from 'vitest'
import { parseExample } from './example'

describe('parseExample', () => {
  it('reads the title, case, steps and takeaway', () => {
    expect(parseExample('Title: A tool call\nCase: Someone asks for a table.\n1. Model: asks for the tool: search\n2. It runs.\nSo: the app runs it. [A › B]\n')).toEqual({
      title: 'A tool call', situation: 'Someone asks for a table.',
      steps: [{ who: 'Model', what: 'asks for the tool: search' }, { who: '', what: 'It runs.' }],
      takeaway: 'the app runs it. [A › B]',
    })
  })
  it('is null without at least two steps', () => {
    expect(parseExample('Title: x\n1. Model: asks')).toBeNull()
    expect(parseExample('some text')).toBeNull()
  })
})
