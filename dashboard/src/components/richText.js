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


// ------------------------------------------------ вставка з Word, Google Docs і сайтів

const BLOCK_TAGS = new Set(['P', 'DIV', 'SECTION', 'ARTICLE', 'HEADER', 'FOOTER', 'MAIN', 'ASIDE', 'TABLE', 'TR', 'FIGURE'])
const SKIP_TAGS = new Set(['SCRIPT', 'STYLE', 'HEAD', 'TITLE', 'META', 'LINK', 'NOSCRIPT', 'TEMPLATE', 'IMG', 'SVG', 'IFRAME', 'OBJECT', 'BUTTON', 'INPUT', 'SELECT', 'TEXTAREA'])

function styleFlags(el) {
  const style = (el.getAttribute?.('style') || '').toLowerCase()
  const weight = style.match(/font-weight\s*:\s*(\w+)/)?.[1]
  return {
    // Google Docs обгортає весь документ у <b style="font-weight:normal">.
    bold: weight ? weight === 'bold' || Number(weight) >= 600 : null,
    italic: /font-style\s*:\s*italic/.test(style) ? true : null,
  }
}

function wrapInline(text, mark) {
  const lead = text.match(/^\s*/)[0], trail = text.match(/\s*$/)[0], core = text.trim()
  if (!core) return text
  // Уже розмічене не обгортаємо вдруге: «****» Markdown не розпізнає.
  if (core.startsWith(mark) && core.endsWith(mark)) return text
  return lead + mark + core + mark + trail
}

function inlineMarkdown(node) {
  if (node.nodeType === 3) return node.nodeValue.replace(/[\s\u00a0]+/g, ' ')
  if (node.nodeType !== 1 || SKIP_TAGS.has(node.nodeName)) return ''
  const tag = node.nodeName
  if (tag === 'BR') return '\n'
  let inner = Array.from(node.childNodes).map(inlineMarkdown).join('')
  const flags = styleFlags(node)
  const bold = flags.bold ?? (tag === 'B' || tag === 'STRONG')
  const italic = flags.italic ?? (tag === 'I' || tag === 'EM')
  if (tag === 'A') {
    const href = (node.getAttribute('href') || '').trim()
    const label = inner.trim()
    if (label && /^(https?:\/\/|\/(?!\/)|mailto:|tel:)/i.test(href) && href !== label) return `[${label}](${href})`
    return inner
  }
  if (bold) inner = wrapInline(inner, '**')
  if (italic) inner = wrapInline(inner, '*')
  return inner
}

function listMarkdown(list, depth) {
  const ordered = list.nodeName === 'OL'
  let n = 0
  return Array.from(list.children).filter((li) => li.nodeName === 'LI').map((li) => {
    const nested = Array.from(li.children).filter((c) => c.nodeName === 'UL' || c.nodeName === 'OL')
    const text = Array.from(li.childNodes).filter((c) => !nested.includes(c)).map(inlineMarkdown).join('').replace(/\s+/g, ' ').trim()
    n += 1
    const line = '  '.repeat(depth) + (ordered ? `${n}. ` : '- ') + text
    return [line, ...nested.map((sub) => listMarkdown(sub, depth + 1))].filter((l) => l.trim()).join('\n')
  }).join('\n')
}

function blocksOf(node, out) {
  for (const child of Array.from(node.childNodes)) {
    if (child.nodeType === 3) { if (child.nodeValue.trim()) out.push({ inline: inlineMarkdown(child) }); continue }
    if (child.nodeType !== 1 || SKIP_TAGS.has(child.nodeName)) continue
    const tag = child.nodeName
    const heading = tag.match(/^H([1-6])$/)
    if (heading) { const text = inlineMarkdown(child).replace(/\*\*/g, '').replace(/\s+/g, ' ').trim(); if (text) out.push({ block: (Number(heading[1]) <= 2 ? '## ' : '### ') + text }); continue }
    if (tag === 'UL' || tag === 'OL') { const text = listMarkdown(child, 0); if (text) out.push({ block: text }); continue }
    if (tag === 'BLOCKQUOTE') { const text = htmlToMarkdown(child); if (text) out.push({ block: text.split('\n').map((l) => (l.trim() ? '> ' + l : '>')).join('\n') }); continue }
    if (tag === 'HR') { out.push({ block: '---' }); continue }
    if (tag === 'TD' || tag === 'TH') { const text = inlineMarkdown(child).trim(); if (text) out.push({ inline: text + ' ' }); continue }
    if (BLOCK_TAGS.has(tag) || tag === 'LI' || tag === 'TBODY' || tag === 'THEAD' || tag === 'BODY' || tag === 'HTML') {
      const hasBlocks = Array.from(child.children).some((c) => BLOCK_TAGS.has(c.nodeName) || /^(H[1-6]|UL|OL|BLOCKQUOTE|HR|TBODY|THEAD)$/.test(c.nodeName))
      if (hasBlocks) { out.push({ break: true }); blocksOf(child, out); out.push({ break: true }); continue }
      const text = inlineMarkdown(child).replace(/[ \t]+\n/g, '\n').replace(/\n[ \t]+/g, '\n').trim()
      if (text) out.push({ block: text })
      continue
    }
    out.push({ inline: inlineMarkdown(child) })
  }
  return out
}

/**
 * HTML з буфера обміну → Markdown редактора: заголовки, абзаци, списки,
 * жирний, курсив, посилання, цитати. Стилі, кольори, шрифти й зображення
 * відкидаються — на сайті й у Mini App текст має однаковий вигляд.
 */
export function htmlToMarkdown(root) {
  const parts = []
  let line = ''
  const flushLine = () => { if (line.trim()) parts.push(line.trim()); line = '' }
  for (const item of blocksOf(root, [])) {
    if (item.inline !== undefined) { line += item.inline; continue }
    flushLine()
    if (item.block) parts.push(item.block)
  }
  flushLine()
  return parts.join('\n\n').replace(/\*\*\s*\*\*/g, '').replace(/\n{3,}/g, '\n\n').trim()
}

/** Чи варто розбирати HTML: звичайний текст із браузера теж приходить як HTML, але без розмітки. */
export function htmlHasStructure(html) {
  return /<(h[1-6]|ul|ol|li|b|strong|i|em|a\s|blockquote|p[\s>]|br)/i.test(String(html || ''))
}
