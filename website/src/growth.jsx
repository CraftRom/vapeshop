// Сторінка товару й кабінет: відгуки покупців, «З цим купують», форма оцінки.
// Завантажується окремо (React.lazy): усе це нижче першого екрана.
import { useMemo, useState } from 'react'
import { Link } from './router.jsx'
import { api, date, productPath, useCatalog, useLoad } from './core.js'
import { Photo, ProductGrid, Stars, reviewsWord as word } from './ui.jsx'
import './growth.css'

export function Reviews({ reviews }) {
  const { data, items, hasMore, loadMore } = reviews
  const [busy, setBusy] = useState(false)
  if (!data) return null
  return (
    <section aria-labelledby="reviews" className="reviews">
      <h2 id="reviews">Відгуки{data.count ? ` · ${data.count}` : ''}</h2>
      {data.count === 0 ? (
        <p className="card muted">Відгуків ще немає. Купили цей товар? Оцініть його в кабінеті після отримання замовлення.</p>
      ) : (
        <div className="card">
          <div className="review-summary">
            <div className="review-score"><strong>{data.average.toLocaleString('uk-UA')}</strong><Stars value={data.average} size={20} /><span className="muted">{data.count} {word(data.count)}</span></div>
            <dl className="review-bars">
              {[5, 4, 3, 2, 1].map((star) => [star, data.distribution[star] || 0]).map(([star, n]) => (
                <div key={star}><dt>{star} ★</dt><dd><span className="bar"><span style={{ width: `${data.count ? Math.round(n * 100 / data.count) : 0}%` }} /></span><span className="muted">{n}</span></dd></div>
              ))}
            </dl>
          </div>
          <ul className="review-list">
            {items.map((r) => (
              <li key={r.id}>
                <div className="review-head"><Stars value={r.rating} /><strong>{r.author}</strong><span className="muted">{date(r.created_at)}</span>{r.verified && <span className="chip-ok">Покупець</span>}</div>
                {r.text && <p>{r.text}</p>}
                {r.reply && <p className="review-reply"><strong>Відповідь магазину:</strong> {r.reply}</p>}
              </li>
            ))}
          </ul>
          {hasMore && <button type="button" className="btn" disabled={busy} onClick={async () => { setBusy(true); try { await loadMore() } finally { setBusy(false) } }}>Показати ще відгуки</button>}
        </div>
      )}
    </section>
  )
}

/** «До цього товару»: под ↔ картриджі тієї ж серії й категорії, що знадобляться разом (product_specs.companions). */
export function Companions({ data }) {
  const catalog = useCatalog()
  const byId = useMemo(() => new Map((catalog.data?.products || []).map((p) => [p.id, p])), [catalog.data])
  const products = (data?.products || []).map((id) => byId.get(id)).filter((p) => p && p.stock > 0)
  if (!products.length && !data?.categories?.length) return null
  return (
    <section aria-labelledby="companions"><h2 id="companions">До цього товару</h2>
      {data.categories.length > 0 && <nav className="chips companions" aria-label="Розділи до цього товару">{data.categories.map((c) => <Link key={c.path} to={c.path} className="chip">{c.name}</Link>)}</nav>}
      {products.length > 0 && <><ProductGrid products={products} aside /><p className="fine">Перед покупкою перевірте, чи підходить картридж саме до вашої моделі.</p></>}
    </section>
  )
}

/** «З цим купують»: пари з реальних замовлень (сервер), картки — з каталогу. */
export function AlsoBought({ ids, data, title = 'З цим купують', exclude = [] }) {
  const catalog = useCatalog()
  const key = [...new Set(ids)].sort((a, b) => a - b).join(',')
  const related = useLoad(() => data ? Promise.resolve(data) : key ? api(`/api/public/related?ids=${key}`) : Promise.resolve({ together: [] }), [key, data])
  const byId = useMemo(() => new Map((catalog.data?.products || []).map((p) => [p.id, p])), [catalog.data])
  const products = (related.data?.together || []).filter((id) => !exclude.includes(id)).map((id) => byId.get(id)).filter((p) => p && p.stock > 0)
  if (!products.length) return null
  return <section aria-labelledby="also-bought"><h2 id="also-bought">{title}</h2><ProductGrid products={products} aside /></section>
}

// ------------------------------------------------------------------ кабінет: оцінити покупки

function StarInput({ value, onChange, name }) {
  return (
    <fieldset className="star-input">
      <legend className="sr-only">Оцінка для «{name}»</legend>
      {[1, 2, 3, 4, 5].map((n) => (
        <label key={n} className={n <= value ? 'on' : ''}>
          <input type="radio" name={`rating-${name}`} value={n} checked={value === n} onChange={() => onChange(n)} />
          <span aria-hidden="true">★</span><span className="sr-only">{n} з 5</span>
        </label>
      ))}
    </fieldset>
  )
}

function ReviewForm({ item, onDone }) {
  const [rating, setRating] = useState(0)
  const [text, setText] = useState('')
  const [state, setState] = useState({ busy: false, error: '' })
  async function submit(event) {
    event.preventDefault()
    if (!rating) { setState({ busy: false, error: 'Оберіть оцінку від 1 до 5 зірок' }); return }
    setState({ busy: true, error: '' })
    try {
      await api('/api/web/reviews', { method: 'POST', body: { order_id: item.order_id, product_id: item.product_id, rating, text } })
      onDone(item)
    } catch (error) { setState({ busy: false, error: error.message }) }
  }
  const id = `review-${item.order_id}-${item.product_id}`
  return (
    <li className="review-form">
      <Photo src={item.photo} alt="" className="thumb" label="" />
      <form onSubmit={submit} aria-labelledby={id + '-name'}>
        <Link id={id + '-name'} to={productPath({ id: item.product_id, name: item.name })}><strong>{item.name}</strong></Link>
        <StarInput value={rating} onChange={setRating} name={item.name} />
        <label className="sr-only" htmlFor={id}>Відгук про «{item.name}»</label>
        <textarea id={id} rows={2} maxLength={1500} value={text} onChange={(e) => setText(e.target.value)} placeholder="Смак, тривалість, враження (необовʼязково)" />
        {state.error && <p className="fine error" role="alert">{state.error}</p>}
        <button className="btn small primary" disabled={state.busy}>{state.busy ? 'Надсилаємо…' : 'Надіслати'}</button>
      </form>
    </li>
  )
}

export function RatePurchases() {
  const pending = useLoad(() => api('/api/web/reviews/pending'), [])
  const [done, setDone] = useState([])
  const items = (pending.data?.items || []).filter((i) => !done.includes(`${i.order_id}:${i.product_id}`))
  if (!pending.data || (!items.length && !done.length)) return null
  return (
    <section className="card" aria-labelledby="rate-title">
      <h2 id="rate-title">Оцініть покупки</h2>
      {done.length > 0 && <p className="notice" role="status">Дякуємо! Відгук зʼявиться на сайті після перевірки.</p>}
      {items.length > 0 && <ul className="review-forms">{items.map((item) => <ReviewForm key={`${item.order_id}:${item.product_id}`} item={item} onDone={(i) => setDone((d) => [...d, `${i.order_id}:${i.product_id}`])} />)}</ul>}
    </section>
  )
}
