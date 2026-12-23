import { useEffect, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'
import { SortSelect } from '../components/Sort'
import { api } from '../api'
import { Empty, ErrorBar, Loading, dateTime, useToast } from '../components/ui'
import { PageHeader } from '../components/page'
import './reviews.css'

// Відгуки покупців сайту: лише з отриманих замовлень (бекенд перевіряє), на сайт
// потрапляють після схвалення тут. Схвалені дають зірки й AggregateRating у Google.
const TABS = [['pending', 'На перевірці'], ['approved', 'Опубліковані'], ['rejected', 'Відхилені']]
const PAGE = 25
// Порядок; значення збігаються з тим, що приймає сервер.
const SORTS = [['', 'Спершу нові'], ['created-asc', 'Спершу старі'], ['rating-asc', 'Спершу низькі оцінки'], ['rating-desc', 'Спершу високі оцінки']]

function Stars({ value }) {
  return <span className="review-stars" aria-label={`Оцінка ${value} з 5`}>{'★'.repeat(value)}<span aria-hidden="true">{'★'.repeat(5 - value)}</span></span>
}

function Review({ review, onChange }) {
  const notify = useToast()
  const [reply, setReply] = useState(review.reply || '')
  const [busy, setBusy] = useState(false)
  async function save(patch, message) {
    setBusy(true)
    try { onChange(await api.storefront.moderate(review.id, patch)); notify(message) }
    catch (err) { notify(err.message, 'bad') } finally { setBusy(false) }
  }
  async function remove() {
    if (!window.confirm('Видалити відгук назавжди? Покупець зможе написати новий.')) return
    setBusy(true)
    try { await api.storefront.removeReview(review.id); onChange(null); notify('Відгук видалено') }
    catch (err) { notify(err.message, 'bad') } finally { setBusy(false) }
  }
  return (
    <li className="card review-item">
      <div className="review-meta">
        <Stars value={review.rating} />
        <strong>{review.author}</strong>
        <span className="faint">{dateTime(review.created_at)}</span>
        <Link to={`/catalog/products/${review.product_id}`}>{review.product_name}</Link>
        <Link to={`/orders/${review.order_id}`} className="faint">Замовлення №{review.order_id}</Link>
      </div>
      {review.text ? <p className="review-text">{review.text}</p> : <p className="faint">Лише оцінка, без тексту.</p>}
      <label className="review-reply">
        <span>Відповідь магазину (видно на сайті)</span>
        <textarea rows={2} maxLength={1000} value={reply} onChange={(e) => setReply(e.target.value)} disabled={busy} />
      </label>
      <div className="review-actions">
        {review.status !== 'approved' && <button className="btn small" disabled={busy} onClick={() => save({ status: 'approved', reply }, 'Опубліковано на сайті')}>Опублікувати</button>}
        {review.status === 'approved' && reply !== (review.reply || '') && <button className="btn small" disabled={busy} onClick={() => save({ reply }, 'Відповідь збережено')}>Зберегти відповідь</button>}
        {review.status !== 'rejected' && <button className="btn small ghost" disabled={busy} onClick={() => save({ status: 'rejected' }, 'Відгук приховано')}>Відхилити</button>}
        <button className="btn small danger" disabled={busy} onClick={remove}>Видалити</button>
        {review.moderated_by && <span className="faint">{review.moderated_by} · {dateTime(review.moderated_at)}</span>}
      </div>
    </li>
  )
}

export default function Reviews() {
  const [status, setStatus] = useState('pending')
  const [page, setPage] = useState(0)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [tick, setTick] = useState(0)
  // Порядок — в адресі: після переходу до замовлення й назад він лишається.
  const [params, setParams] = useSearchParams()
  const rawSort = params.get('sort') || ''
  const sort = SORTS.some(([value]) => value === rawSort) ? rawSort : ''
  const setSort = (value) => {
    setParams((current) => { const next = new URLSearchParams(current); if (value) next.set('sort', value); else next.delete('sort'); return next }, { replace: true })
    setPage(0)
  }
  useEffect(() => {
    let alive = true
    setError('')
    api.storefront.reviews({ status, offset: page * PAGE, limit: PAGE, sort: sort || undefined })
      .then((r) => { if (alive) setData(r) }).catch((e) => { if (alive) setError(e.message) })
    return () => { alive = false }
  }, [status, page, sort, tick])
  // Після дії перечитуємо сторінку: відгук переходить в іншу вкладку, лічильники оновлюються.
  const changed = () => setTick((t) => t + 1)
  return (
    <div className="reviews-page">
      <PageHeader title="Відгуки покупців" description="Відгуки з сайту від покупців з отриманим замовленням. На сайті й у Google зʼявляються після публікації." />
      <div className="segmented" role="group" aria-label="Статус відгуків">
        {TABS.map(([key, label]) => (
          <button key={key} type="button" aria-pressed={status === key} onClick={() => { setStatus(key); setPage(0); setData(null) }}>
            {label}{data?.counts?.[key] ? ` · ${data.counts[key]}` : ''}
          </button>
        ))}
      </div>
      <SortSelect className="reviews-sort" value={sort} onChange={setSort} options={SORTS} />
      <ErrorBar error={error} />
      {!data && !error ? <Loading /> : data && (data.items.length === 0
        ? <Empty title={status === 'pending' ? 'Нових відгуків немає' : 'Тут поки порожньо'}>Покупці можуть оцінити товар у кабінеті сайту після отримання замовлення.</Empty>
        : <ul className="review-queue">{data.items.map((r) => <Review key={r.id} review={r} onChange={changed} />)}</ul>)}
      {data && data.total > PAGE && (
        <div className="review-pages">
          <button className="btn small ghost" disabled={page === 0} onClick={() => setPage(page - 1)}>Назад</button>
          <span className="faint">{page * PAGE + 1}–{Math.min(data.total, (page + 1) * PAGE)} з {data.total}</span>
          <button className="btn small ghost" disabled={(page + 1) * PAGE >= data.total} onClick={() => setPage(page + 1)}>Далі</button>
        </div>
      )}
    </div>
  )
}
