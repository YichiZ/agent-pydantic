/** A markdown table: its header cells and rows, as inline markdown. */
export type Table = { head: string[]; rows: string[][] }

const RULE = /^ {0,3}\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/
const cells = (line: string) => line.trim().replace(/^\|/, '').replace(/(?<!\\)\|$/, '').split(/(?<!\\)\|/)
  .map((c) => c.trim().replaceAll('\\|', '|'))

/** Cuts an answer into markdown and its pipe tables, which react-markdown alone leaves as text. Tables in a code
 * block stay there. ponytail: top-level tables only; use remark-gfm if tables in lists or quotes matter. */
export function splitTables(text: string): (string | Table)[] {
  const lines = text.split('\n')
  const parts: (string | Table)[] = []
  let plain: string[] = []
  let fence = ''
  for (let i = 0; i < lines.length; i++) {
    const mark = /^ {0,3}(`{3,}|~{3,})/.exec(lines[i])?.[1]
    if (mark && !fence) fence = mark
    else if (mark && mark.startsWith(fence)) fence = ''
    const head = lines[i].includes('|') && !fence && !mark ? cells(lines[i]) : []
    const rule = lines[i + 1] ?? ''
    if (head.length === 0 || !rule.includes('-') || !RULE.test(rule) || cells(rule).length !== head.length) {
      plain.push(lines[i])
      continue
    }
    const rows: string[][] = []
    let next = i + 2
    for (; next < lines.length && lines[next].includes('|'); next++) {
      const row = cells(lines[next])
      rows.push(head.map((_, c) => row[c] ?? ''))
    }
    if (plain.join('').trim()) parts.push(plain.join('\n'))
    parts.push({ head, rows })
    plain = []
    i = next - 1
  }
  if (plain.join('').trim()) parts.push(plain.join('\n'))
  return parts
}
