import { BULLET, NUMBER, QUOTE, markdownBlocks } from './richText'

// Попередній перегляд Markdown без сторонньої бібліотеки й без HTML:
// усе будується з React-елементів, тож розмітка з тексту не виконується.
// Сайт рендерить повний Markdown (react-markdown) і, як і тут, вважає
// одинарний Enter новим рядком (website/src/ui.jsx: softBreaks).
function inline(text, keyBase) {
  const out = []
  const re = /(\*\*[^*]+\*\*|__[^_]+__|\*[^*\s][^*]*\*|_[^_\s][^_]*_|\[[^\]]+\]\([^)]+\))/g
  let last = 0, match, i = 0
  while ((match = re.exec(text))) {
    if (match.index > last) out.push(text.slice(last, match.index))
    const token = match[0]
    const key = `${keyBase}-${i++}`
    if (token.startsWith('**') || token.startsWith('__')) out.push(<strong key={key}>{token.slice(2, -2)}</strong>)
    else if (token.startsWith('*') || token.startsWith('_')) out.push(<em key={key}>{token.slice(1, -1)}</em>)
    else {
      const [, label, href] = token.match(/^\[([^\]]+)\]\(([^)]+)\)$/)
      out.push(/^(https:\/\/|\/(?!\/)|mailto:|tel:)/i.test(href)
        ? <a key={key} href={href} target="_blank" rel="noopener noreferrer">{label}</a> : label)
    }
    last = match.index + token.length
  }
  if (last < text.length) out.push(text.slice(last))
  return out
}

export default function MarkdownPreview({ body }) {
  return <div className="blog-prose">{markdownBlocks(body).map((block, i) => {
    const key = 'b' + i
    const { type, lines } = block
    if (type === 'h2') return <h2 key={key}>{inline(lines[0], key)}</h2>
    if (type === 'h3') return <h3 key={key}>{inline(lines[0], key)}</h3>
    if (type === 'hr') return <hr key={key} />
    if (type === 'ul') return <ul key={key}>{lines.map((l, j) => <li key={j}>{inline(l.replace(BULLET, ''), key + j)}</li>)}</ul>
    if (type === 'ol') return <ol key={key}>{lines.map((l, j) => <li key={j}>{inline(l.replace(NUMBER, ''), key + j)}</li>)}</ol>
    if (type === 'quote') return <blockquote key={key}>{inline(lines.map((l) => l.replace(QUOTE, '')).join(' '), key)}</blockquote>
    return <p key={key}>{lines.flatMap((l, j) => j ? [<br key={'br' + j} />, ...inline(l, key + j)] : inline(l, key + j))}</p>
  })}</div>
}
