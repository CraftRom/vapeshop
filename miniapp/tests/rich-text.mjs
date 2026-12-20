// Опис товару й текст категорії з панелі (Markdown) у Mini App: ті самі блоки, що й на сайті.
import { readFileSync } from 'node:fs'
import { fileURLToPath } from 'node:url'
import { build } from 'rolldown'

let failed = 0
function check(ok, label) {
  console.log(`${ok ? '✓' : '✗'} ${label}`)
  if (!ok) failed++
}

const entry = fileURLToPath(new URL('../src/richText.jsx', import.meta.url))
const out = await build({ input: entry, write: false, external: [/^react/], output: { format: 'esm' }, transform: { jsx: { runtime: 'automatic' } } })
const code = out.output[0].code
const mod = await import('data:text/javascript;base64,' + Buffer.from(code.replace(/from\s*["']react\/jsx-runtime["']/g, `from ${JSON.stringify(import.meta.resolve('react/jsx-runtime'))}`)).toString('base64'))
const { renderToStaticMarkup } = await import('react-dom/server')
const html = (text) => renderToStaticMarkup(mod.RichText({ text }))

const sample = '## Як обрати\nКоротко: **смак** і *міцність*.\nДругий рядок\n\n- Elf Bar\n- [Lost Mary](https://example.com)\n1. Відкрити\n2. Затягнутись\n> Примітка\n---\n<script>alert(1)</script>'
const rendered = html(sample)
check(rendered.includes('<h3>Як обрати</h3>'), 'heading becomes a heading')
check(rendered.includes('<p>Коротко: <strong>смак</strong> і <em>міцність</em>.<br/>Другий рядок</p>'), 'bold, italic and line breaks inside a paragraph')
check(rendered.includes('<ul><li>Elf Bar</li><li>Lost Mary</li></ul>'), 'bullet list, link stays as text')
check(rendered.includes('<ol><li>Відкрити</li><li>Затягнутись</li></ol>'), 'numbered list')
check(rendered.includes('<blockquote>Примітка</blockquote>') && rendered.includes('<hr/>'), 'quote and divider')
check(!rendered.includes('<script>') && rendered.includes('&lt;script&gt;'), 'HTML in the text is shown as text, never executed')
check(html('') === '<div class="rich-text"></div>', 'empty text renders nothing')

const catalog = readFileSync('src/screens/Catalog.jsx', 'utf8')
check(/<CategoryAbout\b/.test(catalog) && /aboutGroup\(/.test(catalog), 'catalog shows the chosen category text under the products')
check(readFileSync('src/screens/ProductPage.jsx', 'utf8').includes('<RichText id="product-description"'), 'product page renders the formatted description')

if (failed) { console.error(`${failed} check(s) failed`); process.exit(1) }
