// Попередній перегляд Markdown без сторонньої бібліотеки й без HTML:
// усе будується з React-елементів, тож розмітка з тексту не виконується.
// Сайт рендерить повний Markdown (react-markdown); тут — основне для редактора.
function inline(text, keyBase) {
  const out = []
  const re = /(\*\*[^*]+\*\*|\*[^*]+\*|\[[^\]]+\]\([^)]+\))/g
  let last = 0, match, i = 0
  while ((match = re.exec(text))) {
    if (match.index > last) out.push(text.slice(last, match.index))
    const token = match[0]
    const key = `${keyBase}-${i++}`
    if (token.startsWith('**')) out.push(<strong key={key}>{token.slice(2, -2)}</strong>)
    else if (token.startsWith('*')) out.push(<em key={key}>{token.slice(1, -1)}</em>)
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
  const blocks = String(body || '').replace(/\r/g, '').split(/\n\s*\n/).map((b) => b.trim()).filter(Boolean)
  return <div className="blog-prose">{blocks.map((block, i) => {
    const key = 'b' + i
    if (/^###\s/.test(block)) return <h3 key={key}>{inline(block.replace(/^###\s+/, ''), key)}</h3>
    if (/^##\s/.test(block)) return <h2 key={key}>{inline(block.replace(/^##\s+/, ''), key)}</h2>
    if (/^#\s/.test(block)) return <h2 key={key}>{inline(block.replace(/^#\s+/, ''), key)}</h2>
    const lines = block.split('\n')
    if (lines.every((l) => /^\s*[-*]\s+/.test(l))) return <ul key={key}>{lines.map((l, j) => <li key={j}>{inline(l.replace(/^\s*[-*]\s+/, ''), key + j)}</li>)}</ul>
    if (lines.every((l) => /^\s*\d+[.)]\s+/.test(l))) return <ol key={key}>{lines.map((l, j) => <li key={j}>{inline(l.replace(/^\s*\d+[.)]\s+/, ''), key + j)}</li>)}</ol>
    if (lines.every((l) => /^>\s?/.test(l))) return <blockquote key={key}>{inline(lines.map((l) => l.replace(/^>\s?/, '')).join(' '), key)}</blockquote>
    return <p key={key}>{lines.flatMap((l, j) => j ? [<br key={'br' + j} />, ...inline(l, key + j)] : inline(l, key + j))}</p>
  })}</div>
}
