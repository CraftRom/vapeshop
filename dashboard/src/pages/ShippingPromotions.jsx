import { useEffect, useState } from 'react'
import { api } from '../api'
import './shippingPromotions.css'

export function kyivDate() {
  return new Intl.DateTimeFormat('sv-SE', { timeZone: 'Europe/Kyiv' }).format(new Date())
}

export function ShippingEditor({ source, copy, composing, onSaved, onCancel, disabled = false, onBusy }) {
  const today = kyivDate()
  const editing = source && !copy
  const [categories, setCategories] = useState(null)
  const [categoryError, setCategoryError] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [filter, setFilter] = useState('')
  const [draft, setDraft] = useState(() => ({
    title: copy ? source.title.slice(0, 72) + ' — копія' : source?.title || '',
    starts_on: editing && source.ends_on >= today ? source.starts_on : today,
    ends_on: source?.ends_on >= today ? source.ends_on : today,
    min_qty: source?.min_qty ?? 3,
    min_amount: source?.min_amount ?? 0,
    category_ids: Object.keys(source?.categories || {}).map(Number),
    enabled: copy ? false : source?.enabled ?? true,
  }))

  useEffect(() => {
    let alive = true
    api.categories.list().then(data => {
      if (!Array.isArray(data)) throw new Error()
      if (alive) setCategories(data)
    }).catch(() => { if (alive) setCategoryError(true) })
    return () => { alive = false }
  }, [])

  const missing = categories ? draft.category_ids.filter(id => !categories.some(c => c.id === id)) : []
  const choices = [
    ...missing.map(id => ({ id, name: (source.categories[id] || '#' + id) + ' (видалено)' })),
    ...(categories || []),
  ]
  function field(key) {
    return { value: draft[key], onChange: e => setDraft({ ...draft, [key]: e.target.value }) }
  }
  async function save() {
    if (busy || disabled) return
    if (draft.category_ids.length > 30) return setError('Оберіть до 30 категорій.')
    if (!draft.title.trim() || !draft.starts_on || !draft.ends_on || draft.ends_on < today || draft.starts_on > draft.ends_on) {
      return setError('Вкажіть назву та коректний період акції.')
    }
    const qty = Number(draft.min_qty), amount = Number(draft.min_amount)
    if (!Number.isInteger(qty) || qty < 1 || qty > 2970 || !Number.isInteger(amount) || amount < 0 || amount > 100000000) {
      return setError('Вкажіть цілу кількість від 1 до 2970 та невід’ємну суму в гривнях.')
    }
    setBusy(true)
    onBusy?.(true)
    setError('')
    const body = { ...draft, min_qty: qty, min_amount: amount }
    try {
      const row = editing
        ? await api.shipping.edit(source.id, { ...body, revision: source.revision })
        : await api.shipping.create({ ...body, origin: composing ? 'broadcast' : 'dashboard' })
      onSaved(row)
    } catch (e) {
      setError(e.message)
    } finally {
      setBusy(false)
      onBusy?.(false)
    }
  }
  return <fieldset disabled={busy || disabled} onKeyDown={event => {
    if (event.key === 'Enter' && event.target.tagName === 'INPUT') event.preventDefault()
  }}>
    <p>Безкоштовна доставка для покупців сайту, Mini App та бота. Обидві дати включно, за Києвом. Комісію за післяплату сплачує покупець.</p>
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
    {missing.length > 0 && <p role="alert">Вибрані категорії видалено. Зніміть їх позначки або виберіть інші.</p>}
    <div className="ship-categories">
      {choices.filter(c => c.name.toLowerCase().includes(filter.toLowerCase())).map(c => <label key={c.id}>
        <input type="checkbox" checked={draft.category_ids.includes(c.id)} onChange={e => setDraft({ ...draft, category_ids: e.target.checked
          ? [...draft.category_ids, c.id] : draft.category_ids.filter(id => id !== c.id) })} /> {c.name}
      </label>)}
    </div>
    {categoryError && <p role="alert">Не вдалося завантажити категорії. Відкрийте форму ще раз.</p>}
    <p>{draft.category_ids.length ? 'Рахуються тільки товари вибраних категорій разом.' : 'Рахуються всі товари кошика.'}</p>
    {composing ? <p>Акція запуститься за вибраними датами незалежно від збереження чи відправлення розсилки.</p> :
      <label className="ship-switch">
        <input type="checkbox" checked={draft.enabled} onChange={e => setDraft({ ...draft, enabled: e.target.checked })} />
        {draft.starts_on > today ? 'Запустити у вибраний день' : 'Активувати після збереження'}
      </label>}
    {editing && <p>Зміни діятимуть для нових замовлень і майбутніх розсилок. Уже надіслані повідомлення та оформлені замовлення збережуть попередні умови.</p>}
    {error && <p role="alert">{error}</p>}
    <div className="ship-buttons">
      <button type="button" className="btn" disabled={Boolean(missing.length) || (!categories && Boolean(draft.category_ids.length))} onClick={save}>
        {busy ? 'Зберігаємо…' : composing ? 'Створити й вибрати' : editing ? 'Зберегти зміни' : 'Створити акцію'}
      </button>
      <button type="button" className="btn ghost" onClick={onCancel}>Скасувати</button>
    </div>
  </fieldset>
}

// The broadcast composer uses the same editor and records the new offer immediately.
export default function ShippingPromotions({ selected, onSelect, disabled = false }) {
  const [rows, setRows] = useState([])
  const [expanded, setExpanded] = useState(Boolean(selected))
  const [creating, setCreating] = useState(false)
  const [error, setError] = useState('')
  const today = kyivDate()
  useEffect(() => {
    let alive = true
    api.shipping.list().then(data => {
      if (!alive) return
      if (!Array.isArray(data)) throw new Error('Не вдалося прочитати акції. Оновіть сторінку.')
      setRows(data)
      if (selected) onSelect(data.find(row => row.id === selected) || null)
    }).catch(e => { if (alive) setError(e.message) })
    return () => { alive = false }
  }, [])
  const selectable = rows.filter(row => row.enabled && row.ends_on >= today)
  const active = selectable.filter(row => row.starts_on <= today)
  return <section className="ship-manager" aria-label="Акції на доставку">
    <button className="ship-heading" type="button" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
      <strong>Акції · Безкоштовна доставка</strong>
      <span>{selected ? 'Додано до розсилки' : 'Діють зараз · ' + active.length} {expanded ? '−' : '+'}</span>
    </button>
    {expanded && <>
      <fieldset disabled={disabled}>
        <label>Акція для розсилки
          <select className="input" value={selected || ''} onChange={e => onSelect(rows.find(row => row.id === Number(e.target.value)) || null)}>
            <option value="">Без акції</option>
            {selected && !selectable.some(row => row.id === selected) && <option value={selected} disabled>Недоступна акція #{selected}</option>}
            {selectable.map(row => <option key={row.id} value={row.id}>{row.title} · {row.starts_on} — {row.ends_on}</option>)}
          </select>
        </label>
        <p>Умови додадуться до повідомлення. Усі створені тут акції доступні в розділі «Маркетинг → Акції» незалежно від аудиторії розсилки.</p>
        {error && <p role="alert">{error}</p>}
        {!creating && <button className="btn small" type="button" onClick={() => setCreating(true)}>＋ Створити акцію</button>}
      </fieldset>
      {creating && <ShippingEditor composing disabled={disabled} onCancel={() => setCreating(false)}
        onSaved={row => {
          setRows(old => [row, ...old])
          onSelect(row)
          setCreating(false)
        }} />}
    </>}
  </section>
}
