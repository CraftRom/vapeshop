import { useId, useRef, useState } from 'react'
import MarkdownPreview from './MarkdownPreview'
import { insertLink, insertRule, stats, structure, toggleLines, toggleWrap } from './richText'
import './richTextEditor.css'

// Редактор опису для категорій, субкатегорій і товарів. Зберігає Markdown —
// той самий формат, що рендерить сайт (абзаци, підзаголовки, жирний,
// курсив, списки, посилання). HTML у тексті не виконується ніде.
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

export default function RichTextEditor({ label = 'Опис', value, onChange, hint, maxLength = 20000, rows = 10, placeholder, previewTitle }) {
  const id = useId()
  const area = useRef(null)
  const [preview, setPreview] = useState(false)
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
          <button type="button" className={'btn small' + (!preview ? ' primary' : ' ghost')} aria-pressed={!preview} onClick={() => setPreview(false)}>Редагувати</button>
          <button type="button" className={'btn small' + (preview ? ' primary' : ' ghost')} aria-pressed={preview} onClick={() => setPreview(true)}>Як на сайті</button>
        </div>
      </div>
      {preview ? (
        <div className="rich-editor-preview blog-editor-preview" aria-live="polite">
          {previewTitle && <h2>{previewTitle}</h2>}
          {text.trim() ? <MarkdownPreview body={text} /> : <p className="muted">Текст порожній — на сайті блок не показується.</p>}
        </div>
      ) : (
        <>
          <div className="rich-editor-toolbar" role="toolbar" aria-label="Форматування" aria-controls={id}>
            {TOOLS.map((tool) => (
              <button key={tool.key} type="button" className="rich-tool" title={tool.title} aria-label={tool.title} onClick={() => apply(tool)} onMouseDown={(e) => e.preventDefault()}>{tool.label}</button>
            ))}
            <span className="rich-editor-spacer" />
            <button type="button" className="rich-tool rich-tool-wide" title="Розбити вставлений текст на абзаци, підзаголовки й списки" onClick={tidy} disabled={!text.trim()}>Структурувати</button>
          </div>
          <textarea id={id} ref={area} className="input rich-editor-source" rows={rows} maxLength={maxLength} placeholder={placeholder}
            value={text} onChange={(e) => onChange(e.target.value)} onKeyDown={keyDown} spellCheck />
        </>
      )}
      <div className="rich-editor-foot">
        <small className="faint">{hint || 'Порожній рядок — новий абзац. ## — заголовок, **жирний**, *курсив*, - список.'}</small>
        <small className="faint">{words} слів · {chars} / {maxLength}</small>
      </div>
    </div>
  )
}
