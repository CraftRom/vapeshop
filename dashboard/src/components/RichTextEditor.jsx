import { useId, useRef, useState } from 'react'
import MarkdownPreview from './MarkdownPreview'
import { htmlHasStructure, htmlToMarkdown, insertLink, insertRule, stats, structure, toggleLines, toggleWrap } from './richText'
import './richTextEditor.css'

// Редактор опису для категорій, субкатегорій і товарів. Зберігає Markdown —
// той самий формат, що рендерить сайт (абзаци, підзаголовки, жирний,
// курсив, списки, посилання). HTML у тексті не виконується ніде.
// Режими: «Редагувати», «Поруч» (текст і результат одночасно — типовий на
// широкому екрані) і «Як на сайті». Вставка з Word, Google Docs чи сайту
// зберігає заголовки, списки, жирний і посилання, а стилі відкидає.
const TOOLS = [
  { key: 'h2', label: 'H2', title: 'Заголовок розділу', run: (t, s) => toggleLines(t, s, 'h2') },
  { key: 'h3', label: 'H3', title: 'Підзаголовок', run: (t, s) => toggleLines(t, s, 'h3') },
  { key: 'bold', label: <b>Ж</b>, title: 'Жирний (Ctrl+B)', run: (t, s) => toggleWrap(t, s, '**') },
  { key: 'italic', label: <i>К</i>, title: 'Курсив (Ctrl+I)', run: (t, s) => toggleWrap(t, s, '*') },
  { key: 'ul', label: '• Список', title: 'Маркований список', run: (t, s) => toggleLines(t, s, 'ul') },
  { key: 'ol', label: '1. Список', title: 'Нумерований список', run: (t, s) => toggleLines(t, s, 'ol') },
  { key: 'quote', label: '❝', title: 'Цитата / примітка', run: (t, s) => toggleLines(t, s, 'quote') },
  { key: 'link', label: 'Посилання', title: 'Посилання (Ctrl+K)', run: (t, s) => insertLink(t, s) },
  { key: 'catalog', label: 'На каталог', title: 'Посилання на розділ сайту', run: (t, s) => insertLink(t, s, '/catalog') },
  { key: 'rule', label: '—', title: 'Роздільник', run: (t, s) => insertRule(t, s) },
]
const SHORTCUTS = { b: 'bold', i: 'italic', k: 'link' }
const MODES = [['edit', 'Редагувати'], ['split', 'Поруч'], ['preview', 'Як на сайті']]
const wide = () => typeof window !== 'undefined' && window.matchMedia?.('(min-width: 1200px)').matches

export default function RichTextEditor({ label = 'Опис', value, onChange, hint, maxLength = 20000, rows = 10, placeholder, previewTitle }) {
  const id = useId()
  const area = useRef(null)
  const [mode, setMode] = useState(() => (wide() ? 'split' : 'edit'))
  const text = value || ''

  function apply(tool) {
    const el = area.current
    const selection = { start: el?.selectionStart ?? text.length, end: el?.selectionEnd ?? text.length }
    const result = tool.run(text, selection)
    if (result.value.length > maxLength) return
    onChange(result.value)
    requestAnimationFrame(() => {
      if (!area.current) return
      area.current.focus()
      area.current.setSelectionRange(result.start, result.end)
    })
  }
  function keyDown(event) {
    if (!(event.ctrlKey || event.metaKey) || event.altKey) return
    const tool = TOOLS.find((t) => t.key === SHORTCUTS[event.key.toLowerCase()])
    if (!tool) return
    event.preventDefault()
    apply(tool)
  }
  function paste(event) {
    const html = event.clipboardData?.getData('text/html')
    if (!html || !htmlHasStructure(html) || typeof DOMParser === 'undefined') return
    const markdown = htmlToMarkdown(new DOMParser().parseFromString(html, 'text/html').body)
    if (!markdown) return
    event.preventDefault()
    const el = area.current
    const start = el?.selectionStart ?? text.length, end = el?.selectionEnd ?? text.length
    const before = text.slice(0, start), after = text.slice(end)
    // Вставлені блоки відділяються від сусіднього тексту порожнім рядком.
    const lead = before && !before.endsWith('\n\n') && markdown.includes('\n') ? (before.endsWith('\n') ? '\n' : '\n\n') : ''
    const value = (before + lead + markdown + after).slice(0, maxLength)
    onChange(value)
    const at = Math.min(value.length, before.length + lead.length + markdown.length)
    requestAnimationFrame(() => area.current?.setSelectionRange(at, at))
  }
  function tidy() {
    const next = structure(text)
    if (next !== text && next.length <= maxLength) onChange(next)
  }
  const { chars, words } = stats(text)

  return (
    <div className="rich-editor">
      <div className="rich-editor-head">
        <label htmlFor={id} className="rich-editor-label">{label}</label>
        <div className="rich-editor-modes" role="group" aria-label="Режим">
          {MODES.map(([key, title]) => <button key={key} type="button" className={'btn small' + (mode === key ? ' primary' : ' ghost') + (key === 'split' ? ' rich-mode-split' : '')} aria-pressed={mode === key} onClick={() => setMode(key)}>{title}</button>)}
        </div>
      </div>
      {mode !== 'preview' && (
        <div className="rich-editor-toolbar" role="toolbar" aria-label="Форматування" aria-controls={id}>
          {TOOLS.map((tool) => (
            <button key={tool.key} type="button" className="rich-tool" title={tool.title} aria-label={tool.title} onClick={() => apply(tool)} onMouseDown={(e) => e.preventDefault()}>{tool.label}</button>
          ))}
          <span className="rich-editor-spacer" />
          <button type="button" className="rich-tool rich-tool-wide" title="Розбити вставлений текст на абзаци, підзаголовки й списки" onClick={tidy} disabled={!text.trim()}>Структурувати</button>
        </div>
      )}
      <div className={'rich-editor-body is-' + mode}>
        {mode !== 'preview' && (
          <textarea id={id} ref={area} className="input rich-editor-source" rows={rows} maxLength={maxLength} placeholder={placeholder}
            value={text} onChange={(e) => onChange(e.target.value)} onKeyDown={keyDown} onPaste={paste} spellCheck />
        )}
        {mode !== 'edit' && (
          <div className="rich-editor-preview blog-editor-preview" aria-live={mode === 'preview' ? 'polite' : undefined} aria-label="Як виглядатиме текст">
            {previewTitle && <h2>{previewTitle}</h2>}
            {text.trim() ? <MarkdownPreview body={text} /> : <p className="muted">Текст порожній — на сайті блок не показується.</p>}
          </div>
        )}
      </div>
      <div className="rich-editor-foot">
        <small className="faint">{hint || 'Порожній рядок — новий абзац. ## — заголовок, **жирний**, *курсив*, - список.'}</small>
        <small className="faint">{words} слів · {chars} / {maxLength}</small>
      </div>
    </div>
  )
}
