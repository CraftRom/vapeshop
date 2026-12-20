// Опис із панелі зберігається в Markdown (той самий текст показує сайт).
// Mini App не тягне бібліотеку: тут невеликий розбір тих самих блоків, що дає
// редактор панелі, — підзаголовки, абзаци, списки, цитати, роздільник,
// **жирний** і *курсив*. Посилання стають просто текстом: вихід із Mini App
// посеред картки покупцю не потрібен. HTML не виконується — лише текстові вузли.
const TOKEN = /(\*\*[^*]+\*\*|__[^_]+__|\*[^*\s][^*]*\*|_[^_\s][^_]*_|\[[^\]]+\]\([^)]+\))/g
const HEADING = /^(#{1,6})\s+/
const BULLET = /^\s*[-*+]\s+/
const NUMBER = /^\s*\d+[.)]\s+/
const QUOTE = /^>\s?/
const RULE = /^\s*([-*_])(\s*\1){2,}\s*$/

function inline(text, key) {
  const out = []
  let last = 0, match, i = 0
  TOKEN.lastIndex = 0
  while ((match = TOKEN.exec(text))) {
    if (match.index > last) out.push(text.slice(last, match.index))
    const token = match[0], k = `${key}-${i++}`
    if (token.startsWith('**') || token.startsWith('__')) out.push(<strong key={k}>{token.slice(2, -2)}</strong>)
    else if (token.startsWith('*') || token.startsWith('_')) out.push(<em key={k}>{token.slice(1, -1)}</em>)
    else out.push(token.replace(/^\[([^\]]+)\]\([^)]+\)$/, '$1'))
    last = match.index + token.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

/** Блоки тексту: заголовок, список чи цитата не мусять відділятися порожнім рядком. */
export function richBlocks(text) {
  const blocks = []
  let current = null
  const flush = () => { if (current) blocks.push(current); current = null }
  for (const line of String(text || '').replace(/\r/g, '').split('\n')) {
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

/** Рядки абзацу: одинарний Enter у панелі — новий рядок, як і на сайті. */
function lines(list, key) {
  return list.flatMap((line, i) => (i ? [<br key={`${key}-br${i}`} />] : []).concat(inline(line.trim(), `${key}-${i}`)))
}

/** Опис товару чи категорії з форматуванням. */
export function RichText({ text, className = '', id }) {
  return (
    <div id={id} className={('rich-text ' + className).trim()}>
      {richBlocks(text).map((block, i) => {
        const key = 'b' + i
        if (block.type === 'h2') return <h3 key={key}>{inline(block.lines[0], key)}</h3>
        if (block.type === 'h3') return <h4 key={key}>{inline(block.lines[0], key)}</h4>
        if (block.type === 'hr') return <hr key={key} />
        if (block.type === 'ul') return <ul key={key}>{block.lines.map((l, j) => <li key={j}>{inline(l.replace(BULLET, ''), `${key}-${j}`)}</li>)}</ul>
        if (block.type === 'ol') return <ol key={key}>{block.lines.map((l, j) => <li key={j}>{inline(l.replace(NUMBER, ''), `${key}-${j}`)}</li>)}</ol>
        if (block.type === 'quote') return <blockquote key={key}>{lines(block.lines.map((l) => l.replace(QUOTE, '')), key)}</blockquote>
        return <p key={key}>{lines(block.lines, key)}</p>
      })}
    </div>
  )
}
