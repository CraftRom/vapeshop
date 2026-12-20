// Чисті функції форматування для RichTextEditor: без DOM, тож легко тестуються.
// Кожна приймає текст і виділення { start, end } і повертає новий текст та виділення.

const LINE_PREFIXES = {
  h2: '## ',
  h3: '### ',
  ul: '- ',
  ol: '1. ',
  quote: '> ',
}
const ANY_PREFIX = /^(#{1,6}\s+|[-*+]\s+|\d+[.)]\s+|>\s?)/

function lineRange(text, start, end) {
  const from = text.lastIndexOf('\n', start - 1) + 1
  let to = text.indexOf('\n', end > start && text[end - 1] === '\n' ? end - 1 : end)
  if (to === -1) to = text.length
  return [from, to]
}

/** Заголовок, список чи цитата для кожного рядка виділення; повторне натискання знімає. */
export function toggleLines(text, { start, end }, kind) {
  const prefix = LINE_PREFIXES[kind]
  const [from, to] = lineRange(text, start, end)
  const lines = text.slice(from, to).split('\n')
  const marker = kind === 'ol' ? /^\d+[.)]\s+/ : new RegExp('^' + prefix.trim().replace(/[.*+?^${}()|[\]\\]/g, '\\$&') + '\\s+')
  const has = lines.filter((l) => l.trim()).every((l) => marker.test(l))
  let n = 0
  const next = lines.map((line) => {
    if (!line.trim()) return line
    const bare = line.replace(ANY_PREFIX, '')
    if (has) return bare
    n += 1
    return (kind === 'ol' ? `${n}. ` : prefix) + bare
  }).join('\n')
  // Заголовок — окремий блок: порожній рядок перед ним, щоб текст не злипався.
  let before = text.slice(0, from)
  if (!has && (kind === 'h2' || kind === 'h3') && before && !before.endsWith('\n\n')) before = before.replace(/\n?$/, '\n\n')
  const value = before + next + text.slice(to)
  return { value, start: before.length, end: before.length + next.length }
}

/** Жирний, курсив: обгортає виділення або знімає обгортку. */
export function toggleWrap(text, { start, end }, mark, placeholder = 'текст') {
  const selected = text.slice(start, end)
  const outside = text.slice(start - mark.length, start) === mark && text.slice(end, end + mark.length) === mark
  if (selected && outside) {
    const value = text.slice(0, start - mark.length) + selected + text.slice(end + mark.length)
    return { value, start: start - mark.length, end: end - mark.length }
  }
  if (selected.startsWith(mark) && selected.endsWith(mark) && selected.length > mark.length * 2) {
    const inner = selected.slice(mark.length, -mark.length)
    return { value: text.slice(0, start) + inner + text.slice(end), start, end: start + inner.length }
  }
  // Пробіли по краях виділення лишаються зовні: «**слово **» Markdown не розпізнає.
  const lead = selected.match(/^\s*/)[0], trail = selected.match(/\s*$/)[0]
  const core = selected.trim() || placeholder
  const value = text.slice(0, start) + lead + mark + core + mark + trail + text.slice(end)
  const from = start + lead.length + mark.length
  return { value, start: from, end: from + core.length }
}

/** Посилання: виділений текст стає підписом; адреса виділяється для заміни. */
export function insertLink(text, { start, end }, href = 'https://') {
  const label = text.slice(start, end).trim() || 'текст посилання'
  const chunk = `[${label}](${href})`
  const value = text.slice(0, start) + chunk + text.slice(end)
  const from = start + label.length + 3
  return { value, start: from, end: from + href.length }
}

export function insertRule(text, { start, end }) {
  const before = text.slice(0, start).replace(/\s*$/, '')
  const chunk = (before ? '\n\n' : '') + '---\n\n'
  const value = before + chunk + text.slice(end).replace(/^\s*/, '')
  const at = before.length + chunk.length
  return { value, start: at, end: at }
}

/**
 * Текст, вставлений з Word чи сайту одним шматком: короткі рядки без
 * крапки в кінці, після яких іде звичайний текст, стають підзаголовками,
 * три й більше коротких рядків поспіль — списком, а абзаци розділяються
 * порожнім рядком. Уже розмічені рядки (##, -, 1., >) не змінюються.
 */
export function structure(text) {
  const lines = String(text || '').replace(/\r/g, '').split('\n').map((l) => l.replace(/\s+$/, ''))
  const short = (l) => { const t = l.trim(); return t && !ANY_PREFIX.test(t) && t.length <= 70 && !/[.!?:;,…]$/.test(t) }
  const blocks = []
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i], trimmed = line.trim()
    if (!trimmed) continue
    let run = 0
    while (i + run < lines.length && short(lines[i + run])) run += 1
    if (run >= 3) {
      // Перший рядок після абзацу й останній перед абзацом — підзаголовки
      // («Найпопулярніші моделі» / список / «Чим вони відрізняються»).
      const before = lines.slice(0, i).reverse().find((l) => l.trim())
      const after = lines.slice(i + run).find((l) => l.trim())
      const headFirst = Boolean(before && !short(before)) ? 1 : 0
      const headLast = after && !short(after) && after.trim().length > lines[i + run - 1].trim().length ? 1 : 0
      const items = lines.slice(i + headFirst, i + run - headLast)
      if (items.length >= 2) {
        if (headFirst) blocks.push('## ' + trimmed)
        blocks.push(items.map((l) => '- ' + l.trim()).join('\n'))
        if (headLast) blocks.push('## ' + lines[i + run - 1].trim())
        i += run - 1
        continue
      }
    }
    const next = lines.slice(i + 1).find((l) => l.trim())
    if (short(line) && i > 0 && next && next.trim().length > trimmed.length) { blocks.push('## ' + trimmed); continue }
    const prev = blocks[blocks.length - 1]
    // Рядки списку чи цитати, що вже були розмічені, лишаються одним блоком.
    if (prev && ANY_PREFIX.test(trimmed) && lines[i - 1]?.trim() && ANY_PREFIX.test(prev.split('\n').pop())) {
      blocks[blocks.length - 1] = prev + '\n' + line
      continue
    }
    blocks.push(line)
  }
  return blocks.join('\n\n')
}

/** Скільки слів і символів — для лічильника під редактором. */
export function stats(text) {
  const clean = String(text || '').replace(/[#*_>`[\]()-]/g, ' ').trim()
  return { chars: String(text || '').length, words: clean ? clean.split(/\s+/).length : 0 }
}

// ------------------------------------------------ розбір для попереднього перегляду

export const BULLET = /^\s*[-*+]\s+/
export const NUMBER = /^\s*\d+[.)]\s+/
export const QUOTE = /^>\s?/
const HEADING = /^(#{1,6})\s+/
const RULE = /^\s*([-*_])(\s*\1){2,}\s*$/

/** Блоки тексту: рядок-заголовок, список чи цитата не мусять відділятися порожнім рядком. */
export function markdownBlocks(body) {
  const blocks = []
  let current = null
  const flush = () => { if (current) blocks.push(current); current = null }
  for (const line of String(body || '').replace(/\r/g, '').split('\n')) {
    if (!line.trim()) { flush(); continue }
    const heading = line.match(HEADING)
    if (heading) { flush(); blocks.push({ type: heading[1].length <= 2 ? 'h2' : 'h3', lines: [line.replace(HEADING, '')] }); continue }
    if (RULE.test(line)) { flush(); blocks.push({ type: 'hr', lines: [] }); continue }
    const type = BULLET.test(line) ? 'ul' : NUMBER.test(line) ? 'ol' : QUOTE.test(line) ? 'quote' : 'p'
    if (!current || current.type !== type) { flush(); current = { type, lines: [] } }
    current.lines.push(line)
  }
  flush()
  return blocks
}

