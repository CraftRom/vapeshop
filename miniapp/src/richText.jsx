// Опис із панелі зберігається в Markdown (той самий текст показує сайт).
// Mini App не тягне бібліотеку: заголовки й **жирний** — <strong>, *курсив* —
// <em>, пункти списку — «•». Посилання стають просто текстом: вихід із Mini App
// посеред картки товару покупцю не потрібен. HTML не виконується.
const TOKEN = /(\*\*[^*]+\*\*|__[^_]+__|\*[^*\s][^*]*\*|\[[^\]]+\]\([^)]+\))/g

function inline(text, key) {
  const out = []
  let last = 0, match, i = 0
  TOKEN.lastIndex = 0
  while ((match = TOKEN.exec(text))) {
    if (match.index > last) out.push(text.slice(last, match.index))
    const token = match[0], k = `${key}-${i++}`
    if (token.startsWith('**') || token.startsWith('__')) out.push(<strong key={k}>{token.slice(2, -2)}</strong>)
    else if (token.startsWith('*')) out.push(<em key={k}>{token.slice(1, -1)}</em>)
    else out.push(token.replace(/^\[([^\]]+)\]\([^)]+\)$/, '$1'))
    last = match.index + token.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

/** Рядки опису як React-вузли для контейнера з white-space: pre-wrap. */
export function richLines(text) {
  return String(text || '').replace(/\r/g, '').split('\n').flatMap((line, i) => {
    const key = 'l' + i
    const heading = line.match(/^#{1,6}\s+(.*)$/)
    const node = heading ? <strong key={key}>{inline(heading[1], key)}</strong>
      : /^\s*([-*_])(\s*\1){2,}\s*$/.test(line) ? '—'
      : /^\s*[-*+]\s+/.test(line) ? ['• ', ...inline(line.replace(/^\s*[-*+]\s+/, ''), key)]
      : /^>\s?/.test(line) ? <em key={key}>{inline(line.replace(/^>\s?/, ''), key)}</em>
      : inline(line, key)
    return i ? ['\n', node] : [node]
  })
}
