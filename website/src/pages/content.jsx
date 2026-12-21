import { useState } from 'react'
import { Link, useRoute, usePageMeta } from '../router.jsx'
import { api, date, useConfig, useLoad } from '../core.js'
import { Breadcrumbs, Empty, ErrorState, NotFound, Photo, Text, headingId } from '../ui.jsx'
import { PostCard } from './shop.jsx'
import { ShippingSchedule } from '../schedule.jsx'

// ------------------------------------------------------------------ блог

export function Blog() {
  const { params, go } = useRoute()
  const q = params.get('q') || '', rubric = params.get('rubric') || ''
  const [draft, setDraft] = useState(q)
  const [limit, setLimit] = useState(12)
  const list = useLoad(() => api(`/api/public/blog?${new URLSearchParams({ q, rubric, limit: String(limit) })}`), [q, rubric, limit])
  usePageMeta('Блог', 'Статті й поради від магазину Vapora')
  const nav = (changes) => {
    const next = new URLSearchParams(params)
    Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)))
    go('/blog' + (next.toString() ? '?' + next : ''), { scroll: false })
  }
  return (
    <>
      <Breadcrumbs items={[{ label: 'Блог' }]} />
      <h1>Блог</h1>
      <form className="search-page" role="search" aria-label="Пошук у блозі" onSubmit={(e) => { e.preventDefault(); nav({ q: draft.trim() }) }}>
        <label className="sr-only" htmlFor="blog-q">Пошук статей</label>
        <input id="blog-q" type="search" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Пошук статей" />
        <button className="btn" type="submit">Знайти</button>
      </form>
      {list.data?.rubrics?.length > 0 && (
        <div className="chips" role="group" aria-label="Рубрики">
          <button type="button" className="chip" aria-pressed={!rubric} onClick={() => nav({ rubric: '' })}>Усі</button>
          {list.data.rubrics.map((r) => <button type="button" key={r} className="chip" aria-pressed={rubric === r} onClick={() => nav({ rubric: r })}>{r}</button>)}
        </div>
      )}
      {list.error ? <ErrorState error={list.error} onRetry={list.reload} />
        : !list.data ? <div className="grid posts">{[0, 1, 2].map((i) => <div key={i} className="card post skeleton"><div className="photo wide sk" /><div className="sk line" /></div>)}</div>
        : list.data.items.length === 0 ? <Empty icon="search" title={q || rubric ? 'Статей не знайдено' : 'Статті готуються'} text={q || rubric ? 'Спробуйте інший запит або рубрику.' : 'Зазирніть трохи згодом.'} />
        : (
          <>
            <div className="grid posts">{list.data.items.map((post) => <PostCard key={post.id} post={post} />)}</div>
            {list.data.total > list.data.items.length && <button className="btn center-btn" onClick={() => setLimit(Math.min(30, limit + 12))}>Показати ще</button>}
          </>
        )}
    </>
  )
}

export function Article({ slug }) {
  const { go } = useRoute()
  const post = useLoad(() => api(`/api/public/blog/${encodeURIComponent(slug)}`), [slug])
  const p = post.data
  usePageMeta(p?.seo_title || p?.title || 'Стаття', p?.seo_description)
  if (p && p.canonical_slug && p.canonical_slug !== slug) { go(`/blog/${p.canonical_slug}`, { replace: true }); return null }
  if (post.error?.status === 404) return <NotFound />
  if (post.error) return <ErrorState error={post.error} onRetry={post.reload} />
  if (!p) return <article className="card article"><div className="sk line" /><div className="sk line" /><div className="sk line short" /></article>
  const toc = [...(p.body || '').matchAll(/^##\s+(.+)$/gm)].map((m) => m[1].trim())
  return (
    <>
      <Breadcrumbs items={[{ label: 'Блог', to: '/blog' }, { label: p.title }]} />
      <div className="article-layout">
        <article className="card article">
          <p className="meta">{[p.rubric, date(p.published_at), `${p.reading_minutes} хв читання`].filter(Boolean).join(' · ')}</p>
          <h1>{p.title}</h1>
          {p.excerpt && <p className="lead muted">{p.excerpt}</p>}
          {p.cover_url && <Photo src={p.cover_url} alt={p.cover_alt} className="wide cover" />}
          <Text>{p.body}</Text>
          <p className="fine">Автор: {p.author_name}{p.updated_at && <> · оновлено {date(p.updated_at)}</>}</p>
        </article>
        {toc.length > 1 && (
          <aside className="card toc" aria-label="Зміст статті">
            <h2>Зміст</h2>
            <ol>{toc.map((t) => <li key={t}><a href={`#${headingId(t)}`}>{t}</a></li>)}</ol>
          </aside>
        )}
      </div>
      {p.related?.length > 0 && <section aria-labelledby="related-posts"><h2 id="related-posts">Повʼязані матеріали</h2><div className="grid posts">{p.related.map((r) => <PostCard key={r.id} post={r} />)}</div></section>}
    </>
  )
}

// ------------------------------------------------------------------ документи

const GROUPS = { delivery: ['delivery', 'payment', 'returns'], payment: ['delivery', 'payment', 'returns'], returns: ['delivery', 'payment', 'returns'],
  offer: ['offer', 'terms', 'privacy'], terms: ['offer', 'terms', 'privacy'], privacy: ['offer', 'terms', 'privacy'], about: ['about'] }
const LABELS = { delivery: 'Доставка', payment: 'Оплата', returns: 'Повернення', offer: 'Оферта', terms: 'Умови', privacy: 'Конфіденційність', about: 'Про магазин' }

/** Спільний шаблон довідкових і юридичних сторінок (тексти — з панелі «Документи»). */
export function DocPage({ docKey }) {
  const doc = useLoad(() => api(`/api/public/pages/${docKey}`), [docKey])
  const config = useConfig()
  usePageMeta(doc.data?.title || LABELS[docKey])
  const siblings = GROUPS[docKey] || []
  return (
    <>
      <Breadcrumbs items={[{ label: doc.data?.title || LABELS[docKey] }]} />
      {siblings.length > 1 && <nav className="chips" aria-label="Інші сторінки довідки">{siblings.map((k) => <Link key={k} className="chip" to={`/${k}`} aria-current={k === docKey ? 'page' : undefined}>{LABELS[k]}</Link>)}</nav>}
      {doc.error ? <ErrorState error={doc.error} onRetry={doc.reload} /> : !doc.data ? <article className="card article"><div className="sk line" /><div className="sk line" /></article> : (
        <article className="card article">
          <h1>{doc.data.title}</h1>
          {doc.data.legal && !doc.data.seller_ready && <p className="notice warn">Реквізити продавця ще заповнюються. Перед покупкою уточніть їх у менеджера.</p>}
          {docKey === 'delivery' && <ShippingSchedule shipping={config.data?.shipping} />}
          <Text>{doc.data.body}</Text>
          {doc.data.updated_at && <p className="fine">Оновлено {date(doc.data.updated_at)}</p>}
        </article>
      )}
    </>
  )
}

export function Contacts() {
  const config = useConfig()
  usePageMeta('Контакти та підтримка')
  const c = config.data?.contacts || {}
  const d = config.data?.delivery
  const faq = [
    ['Як дізнатися статус замовлення?', 'Статус видно в кабінеті на сайті та в повідомленнях Telegram, якщо його привʼязано. Номер ТТН зʼявляється після відправлення.'],
    ['Скільки коштує доставка?', d ? `За тарифами Нової пошти, від ${d.cost_from} грн. Строк — ${d.days}.` : 'За тарифами Нової пошти.'],
    ['Чи можна скасувати замовлення?', 'Так, поки його не передано в роботу: кнопка «Скасувати» на сторінці замовлення. Далі — через менеджера.'],
    ['Чому потрібне підтвердження віку?', `Продаж продукції дозволений лише особам від ${config.data?.min_age || 18} років. Вік перевіряється й під час отримання.`],
  ]
  return (
    <>
      <Breadcrumbs items={[{ label: 'Контакти' }]} />
      <h1>Контакти та підтримка</h1>
      {config.error ? <ErrorState error={config.error} onRetry={config.reload} /> : (
        <div className="two-col">
          <section className="card">
            <h2>Звʼязок</h2>
            <dl className="specs plain">
              {c.phone && <div><dt>Телефон</dt><dd><a href={`tel:${c.phone.replace(/[^+\d]/g, '')}`}>{c.phone}</a></dd></div>}
              {c.email && <div><dt>Пошта</dt><dd><a href={`mailto:${c.email}`}>{c.email}</a></dd></div>}
              {(c.hours_lines?.length || c.hours) && <div><dt>Графік підтримки</dt><dd>{(c.hours_lines || [c.hours]).map((line, i) => <span key={line} className="hours-line">{i > 0 && <br />}{line}</span>)}</dd></div>}
              {c.address && <div><dt>Адреса для листування</dt><dd>{c.address}</dd></div>}
            </dl>
            <div className="hero-actions">
              {c.bot && <a className="btn primary" href={c.bot} target="_blank" rel="noopener noreferrer">Написати в Telegram</a>}
              {c.miniapp && <a className="btn" href={c.miniapp} target="_blank" rel="noopener noreferrer">Відкрити Mini App</a>}
            </div>
            {(c.instagram || c.telegram_channel) && <p className="fine">Ми в мережах: {c.instagram && <a href={c.instagram} target="_blank" rel="noopener noreferrer">Instagram</a>}{c.instagram && c.telegram_channel && ' · '}{c.telegram_channel && <a href={c.telegram_channel} target="_blank" rel="noopener noreferrer">Telegram-канал</a>}</p>}
          </section>
          {config.data?.shipping && <ShippingSchedule shipping={config.data.shipping} className="card" />}
          <section className="card accordion" aria-labelledby="faq-title">
            <h2 id="faq-title">Часті питання</h2>
            {faq.map(([qq, a]) => <details key={qq}><summary>{qq}</summary><p>{a}</p></details>)}
          </section>
        </div>
      )}
    </>
  )
}

// Системні стани живуть в ui.jsx (у стартовому шматку); тут — для зворотної сумісності.
export { Maintenance, NotFound } from '../ui.jsx'
