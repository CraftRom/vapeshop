import { useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { api } from '../api'
import { PageHeader } from '../components/page'
import { StateBadge } from '../components/StateBadge'
import { Empty, ErrorBar, Loading, Modal, useToast } from '../components/ui'
import { useVisiblePolling } from '../components/useVisiblePolling'
import { ShippingEditor, kyivDate } from './ShippingPromotions'
import './promotions.css'

const statuses = {
  all: ['Усі'],
  active: ['Активні', 'Активна', 'success'],
  scheduled: ['Заплановані', 'Запланована', 'info'],
  paused: ['Призупинені', 'Призупинена', 'warning'],
  ended: ['Завершені', 'Завершена'],
  archived: ['Архів', 'В архіві'],
}
const delivery = {
  draft: 'Чернетка', scheduled: 'Заплановано', sending: 'Надсилається',
  sent: 'Надіслано', failed: 'Помилка',
}
const dateLabel = value => value.split('-').reverse().join('.')
const matches = (row, key) => key === 'all' ? row.status !== 'archived' : row.status === key

function Offer({ row, edit, change, busy }) {
  const { status, enabled } = row
  const [, label, tone] = statuses[status]
  const future = row.starts_on > kyivDate()
  const categories = Object.values(row.categories)
  const linked = row.broadcasts
  return <article className={'offer-card is-' + status}>
    <div className="offer-heading">
      <StateBadge tone={tone}>{label}</StateBadge>
      <span>№{row.id} · {row.origin === 'broadcast' ? 'Створено в розсилці' :
        row.origin === 'dashboard' ? 'Створено в панелі' : 'Джерело невідоме'}</span>
    </div>
    <h2>{row.title}</h2>
    <div className="offer-terms">
      <div><small>Період за Києвом</small>{dateLabel(row.starts_on)} — {dateLabel(row.ends_on)}</div>
      <div><small>Безкоштовна доставка</small>Від {row.min_qty} шт.{row.min_amount > 0 && ' і від ' + row.min_amount.toLocaleString('uk-UA') + ' грн'}</div>
      <div><small>Категорії</small>{categories.join(', ') || 'Весь каталог'}</div>
    </div>
    {linked.length > 0 && <details>
      <summary>Пов’язані розсилки · {linked.length}</summary>
      {linked.map(b => <p key={b.id}>№{b.id} · {b.title} · {delivery[b.status] || b.status}
        {b.status === 'scheduled' && b.scheduled_at && ' · ' + new Date(b.scheduled_at).toLocaleString('uk-UA', { timeZone: 'Europe/Kyiv' }) + ' за Києвом'}</p>)}
    </details>}
    <fieldset className="offer-actions" disabled={busy}>
      {status === 'archived' ? <button className="btn small" onClick={() => change(row, 'restore')}>Відновити</button> : <>
        {status !== 'ended' && <>
          {future && <button className="btn small" onClick={() => change(row, 'now')}>Активувати зараз</button>}
          {enabled ? <button className="btn small ghost" onClick={() => change(row, 'pause')}>Призупинити</button> :
            <button className="btn small" onClick={() => change(row, 'enable')}>{future ? 'Запланувати' : 'Активувати'}</button>}
        </>}
        <button className={'btn small' + (enabled || status === 'ended' ? '' : ' ghost')} onClick={() => edit({ row })}>
          {status === 'ended' ? 'Поновити' : 'Редагувати'}
        </button>
      </>}
      <button className="btn small ghost" onClick={() => edit({ row, copy: true })}>Дублювати</button>
      {status !== 'archived' && <button className="btn small ghost" onClick={() => change(row, 'archive')}>В архів</button>}
    </fieldset>
  </article>
}

const confirmAction = {
  pause: ['Призупинити', 'Покупці більше не зможуть скористатися акцією. Її можна активувати знову.'],
  archive: ['В архів', 'Акцію буде вимкнено. Її можна відновити з архіву без автоматичного запуску.'],
  now: ['Активувати зараз', 'Початок акції перенесеться на сьогодні за київським часом.'],
}

export default function Promotions() {
  const [params, setParams] = useSearchParams()
  const selected = params.get('offer')
  const [rows, setRows] = useState(null)
  const [tab, setTab] = useState('all')
  const [origin, setOrigin] = useState('')
  const [query, setQuery] = useState('')
  const [editor, setEditor] = useState(null)
  const [confirm, setConfirm] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const requestId = useRef(0)
  const notify = useToast()

  async function load() {
    const id = ++requestId.current
    try {
      const data = await api.shipping.list()
      if (id !== requestId.current) return
      if (!Array.isArray(data)) throw new Error('Не вдалося прочитати акції.')
      setRows(data)
      setError('')
    } catch (e) {
      if (id === requestId.current) setError(e.message)
    }
  }
  useVisiblePolling(load, 30000, { immediate: true, enabled: !busy && !editor && !confirm })

  function reset() {
    setParams({}, { replace: true })
    setOrigin('')
    setTab('all')
    setQuery('')
  }
  function saved(row) {
    requestId.current++
    setRows(old => [row, ...(old || []).filter(item => item.id !== row.id)])
    if (editor && (!editor.row || editor.copy)) reset()
    else if (!selected && !matches(row, tab) && row.status !== 'archived') setTab(row.status)
    setEditor(null)
    notify('Акція «' + row.title + '» · ' + statuses[row.status][1])
  }
  async function change(row, action, confirmed = false) {
    if (busy) return
    if (!confirmed && confirmAction[action]) return setConfirm({ row, action })
    setBusy(true)
    try {
      const updated = action === 'archive' || action === 'restore'
        ? await api.shipping.archive(row, action === 'archive')
        : await api.shipping.toggle(row, action !== 'pause', action === 'now')
      saved(updated)
    } catch (e) {
      notify(e.message, 'bad')
    } finally {
      setConfirm(null)
      setBusy(false)
    }
  }

  const needle = query.trim().toLowerCase()
  const filtered = (rows || []).filter(row => selected ? String(row.id) === selected :
    (!origin || row.origin === origin) && [row.title, '№' + row.id, ...Object.values(row.categories),
      ...row.broadcasts.map(b => b.title)].join(' ').toLowerCase().includes(needle))
  const visible = selected ? filtered : filtered.filter(row => matches(row, tab))
  return <div className="offers-page">
    <PageHeader title="Акції" help="promos"
      description="Безкоштовна доставка на сайті, у Mini App та боті. Дати включно за київським часом."
      actions={<button className="btn" disabled={busy} onClick={() => setEditor({})}>Створити акцію</button>} />
    {selected ? <button className="btn ghost" onClick={reset}>← Усі акції</button> : <>
      <div className="offer-filters">
        <input className="input" type="search" placeholder="Назва, номер, категорія або розсилка" aria-label="Пошук акцій"
          value={query} onChange={e => setQuery(e.target.value)} />
        <select className="input" aria-label="Джерело акції" value={origin} onChange={e => setOrigin(e.target.value)}>
          <option value="">Усі джерела</option><option value="broadcast">З розсилок</option><option value="dashboard">З панелі</option>
        </select>
      </div>
      <div className="offer-tabs">
        {Object.entries(statuses).map(([key, [title]]) => <button key={key} aria-pressed={tab === key} onClick={() => setTab(key)}>
          {title} <span>{filtered.filter(row => matches(row, key)).length}</span>
        </button>)}
      </div>
    </>}
    <ErrorBar error={error} />
    {error && <button className="btn ghost" onClick={load}>Повторити запит</button>}
    {!rows && !error && <Loading />}
    {rows && !visible.length && <Empty title={rows.length ? 'Акцій за цими умовами немає' : 'Акцій ще немає'}>
      {rows.length ? <button className="btn ghost" onClick={reset}>Показати всі акції</button> :
        'Створіть акцію тут або в редакторі розсилки. Обидва способи додадуть її до цього списку.'}
    </Empty>}
    {visible.map(row => <Offer key={row.id} row={row} busy={busy} edit={setEditor} change={change} />)}
    {editor && <Modal title={editor.copy ? 'Копія акції' : editor.row ? 'Редагування акції' : 'Нова акція'}
      onClose={() => !busy && setEditor(null)} className="offer-modal">
      <div className="ship-manager">
        <ShippingEditor source={editor.row} copy={editor.copy} onBusy={setBusy} onSaved={saved} onCancel={() => setEditor(null)} />
      </div>
    </Modal>}
    {confirm && <Modal title={confirmAction[confirm.action][0]} onClose={() => !busy && setConfirm(null)}
      footer={<>
        <button className="btn ghost" disabled={busy} onClick={() => setConfirm(null)}>Скасувати</button>
        <button className="btn" disabled={busy} onClick={() => change(confirm.row, confirm.action, true)}>{confirmAction[confirm.action][0]}</button>
      </>}>
      <strong style={{ overflowWrap: 'anywhere' }}>{confirm.row.title}</strong>
      <p>{confirmAction[confirm.action][1]}</p>
      {confirm.row.broadcasts.length > 0 && <p>{confirm.action === 'now' ? 'Перевірте дати в пов’язаних розсилках.' :
        'Якщо акція вимкнена на момент надсилання, пов’язані розсилки зупиняться. Уже надіслані повідомлення залишаться без змін.'}</p>}
    </Modal>}
  </div>
}
