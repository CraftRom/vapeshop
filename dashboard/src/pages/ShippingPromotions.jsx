import { useEffect, useState } from 'react'
import { api } from '../api'
import './shippingPromotions.css'

const states = { active: 'Діє', scheduled: 'Заплановано', ended: 'Завершено', paused: 'Призупинено' }

function kyivDate() {
  return new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Kyiv' }).format(new Date())
}

export default function ShippingPromotions({ selected, onSelect, disabled = false }) {
  const composing = Boolean(onSelect)
  const [rows, setRows] = useState([])
  const [expanded, setExpanded] = useState(Boolean(selected))
  const [creating, setCreating] = useState(false)
  const [categories, setCategories] = useState([])
  const [draft, setDraft] = useState(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState('')
  const today = kyivDate()
  useEffect(() => {
    let alive = true
    api.shipping.list().then(data => {
      if (!alive) return
      if (!Array.isArray(data)) throw new Error('Не вдалося прочитати акції. Оновіть сторінку.')
      setRows(data)
      if (selected) onSelect?.(data.find(row => row.id === selected) || null)
    }).catch(e => { if (alive) setError(e.message) })
    return () => { alive = false }
  }, [])
  const selectable = rows.filter(row => row.enabled && row.ends_on >= today)
  const active = selectable.filter(row => row.starts_on <= today)
  function start() {
    setError('')
    setFilter('')
    setDraft({ title: '', starts_on: today, ends_on: today, min_qty: 3, min_amount: 0, category_ids: [] })
    setCreating(true)
    api.categories.list().then(data => setCategories(Array.isArray(data) ? data : [])).catch(() => setError('Не вдалося завантажити категорії. Для всього каталогу вибір не потрібен.'))
  }
  function field(key) {
    return { value: draft[key], onChange: e => setDraft({ ...draft, [key]: e.target.value }) }
  }
  async function save() {
    if (busy || disabled) return
    if (draft.category_ids.length > 30) { setError('Оберіть до 30 категорій.'); return }
    if (!draft.title.trim() || !draft.starts_on || !draft.ends_on || draft.ends_on < today || draft.starts_on > draft.ends_on) {
      setError('Вкажіть назву та коректний період акції.')
      return
    }
    const qty = Number(draft.min_qty), amount = Number(draft.min_amount)
    if (!Number.isInteger(qty) || qty < 1 || qty > 2970 || !Number.isInteger(amount) || amount < 0 || amount > 100000000) {
      setError('Вкажіть цілу кількість від 1 до 2970 та невід’ємну суму в гривнях.')
      return
    }
    setBusy(true)
    setError('')
    try {
      const row = await api.shipping.create({ ...draft, min_qty: qty, min_amount: amount })
      setRows(old => [row, ...old])
      onSelect?.(row)
      setCreating(false)
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  async function toggle(row) {
    setBusy(true)
    setError('')
    try {
      const updated = await api.shipping.toggle(row.id, !row.enabled)
      setRows(old => old.map(x => x.id === row.id ? updated : x))
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  return <section className="ship-manager" aria-label="Акції на доставку">
    <button className="ship-heading" type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      <strong>Акції · Безкоштовна доставка</strong>
      <span>{composing && selected ? 'Додано до розсилки' : 'Діють зараз · ' + active.length} {expanded ? '−' : '+'}</span>
    </button>
    {expanded && <fieldset disabled={busy || disabled} onKeyDown={event => {
      if (event.key === 'Enter' && event.target.tagName === 'INPUT') event.preventDefault()
    }}>
      <p>Акція діє для всіх покупців на сайті, у Mini App та боті. Дати включно, за Києвом. Комісію за післяплату сплачує покупець.</p>
      {composing && <>
        <label>Акція для розсилки
          <select className="input" value={selected || ''} onChange={e => onSelect(rows.find(row => row.id === Number(e.target.value)) || null)}>
            <option value="">Без акції</option>
            {selected && !selectable.some(row => row.id === selected) && <option value={selected} disabled>Недоступна акція #{selected}</option>}
            {selectable.map(row => <option key={row.id} value={row.id}>{row.title} · {row.starts_on} — {row.ends_on}</option>)}
          </select>
        </label>
        <p>Умови додадуться до повідомлення. Час надсилання й аудиторія розсилки не змінюють період і доступність акції.</p>
      </>}
      {!composing && rows.map(row => <div className="ship-entry" key={row.id}>
        <div><b>{states[row.status]} · #{row.id}</b><div>{row.description}</div></div>
        {row.ends_on >= today && <button className="btn ghost small" type="button" onClick={() => toggle(row)}>{row.enabled ? 'Призупинити' : 'Відновити'}</button>}
      </div>)}
      {!creating ? <button className="btn small" type="button" onClick={start}>＋ Створити акцію</button> : <>
        <label>Назва акції<input className="input" maxLength={80} placeholder="Наприклад, Вихідні без витрат на доставку" {...field('title')} /></label>
        <div className="ship-fields">
          <label>Діє з<input type="date" className="input" {...field('starts_on')} /></label>
          <label>Діє до включно<input type="date" className="input" min={draft.starts_on > today ? draft.starts_on : today} {...field('ends_on')} /></label>
          <label>Від кількості, шт.<input className="input" type="number" min="1" max="2970" {...field('min_qty')} /></label>
          <label>Від суми, грн<input className="input" type="number" min="0" {...field('min_amount')} /></label>
        </div>
        <p>Обидві умови мають виконуватися одночасно. Сума до знижок. Укажіть 0 для акції лише за кількістю.</p>
        <label>Категорії · {draft.category_ids.length || 'весь каталог'}
          <input className="input" placeholder="Знайти категорію" value={filter} onChange={e => setFilter(e.target.value)} />
        </label>
        <div className="ship-categories">
          {categories.filter(c => c.name.toLowerCase().includes(filter.toLowerCase())).map(c => <label key={c.id}>
            <input type="checkbox" checked={draft.category_ids.includes(c.id)} onChange={e => setDraft({ ...draft, category_ids: e.target.checked
              ? [...draft.category_ids, c.id] : draft.category_ids.filter(id => id !== c.id) })} /> {c.name}
          </label>)}
        </div>
        <p>{draft.category_ids.length ? 'Рахуються тільки товари вибраних категорій разом.' : 'Рахуються всі товари кошика.'} Після створення акція запуститься за датами незалежно від розсилки.</p>
        <div className="ship-buttons">
          <button type="button" className="btn" onClick={save}>{composing ? 'Створити й вибрати' : 'Створити за цими умовами'}</button>
          <button type="button" className="btn ghost" onClick={() => setCreating(false)}>Скасувати</button>
        </div>
      </>}
    </fieldset>}
    {error && expanded && <p role="alert">{error}</p>}
  </section>
}
