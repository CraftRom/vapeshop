import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { api } from '../api'
import { ErrorBar, Loading } from '../components/ui'
import { PageHeader } from '../components/page'
import './seo.css'

// SEO та індексація: автоматичний аудит (backend/shop/services/seo_audit.py)
// і перелік того, що система робить сама. Перевірки — за настановами Google:
// унікальні title й description, корисний вміст, справні внутрішні посилання.
const LEVEL = { error: ['bad', 'Важливо'], warn: ['warn', 'Варто виправити'], info: ['info', 'Порада'] }

const AUTOMATIC = [
  ['Теги на сервері', 'title, description, canonical, Open Graph і JSON-LD для кожної сторінки — у HTML ще до JavaScript.'],
  ['Структуровані дані', 'Product з ціною й наявністю, CollectionPage з переліком товарів, BreadcrumbList, OnlineStore з логотипом і контактами, BlogPosting.'],
  ['Sitemap', 'Товари, категорії, субкатегорії, статті й фото; дата зміни — з бази. Оновлюється під час збереження.'],
  ['Одна адреса — одна сторінка', 'Стара назва в адресі, «/» у кінці, старе ?sub= — переадресація 301 на канонічну. Фільтри й пошук — noindex.'],
  ['Справжні 404', 'Видалений чи прихований товар віддає 404, а не порожню сторінку.'],
  ['Субкатегорії — окремі сторінки', 'Бренди й лінійки мають власні адреси й тексти: під запити на кшталт «elf bar купити».'],
  ['Bing та інші пошуковики IndexNow', 'Про нові й змінені сторінки повідомляє одразу (якщо задано ключ). Google бере зміни із sitemap.'],
]

function Check({ check }) {
  const [open, setOpen] = useState(check.level === 'error' && check.count > 0)
  const [tone, label] = check.count ? LEVEL[check.level] : ['ok', 'Гаразд']
  return (
    <section className={'card seo-check' + (check.count ? '' : ' is-ok')}>
      <button type="button" className="seo-check-head" aria-expanded={open} onClick={() => setOpen(!open)} disabled={!check.count}>
        <span className={'chip ' + tone}>{label}</span>
        <strong>{check.title}</strong>
        <span className="seo-check-count">{check.count || '✓'}</span>
      </button>
      {open && check.count > 0 && (
        <div className="seo-check-body">
          <p className="muted">{check.hint}</p>
          <ul>
            {check.items.map((item, i) => (
              <li key={i}>
                <Link to={item.href}>{item.label}</Link>
                {item.detail && <span className="faint"> — {item.detail}</span>}
              </li>
            ))}
          </ul>
          {check.count > check.items.length && <p className="faint">І ще {check.count - check.items.length}. Виправте ці — і список оновиться.</p>}
        </div>
      )}
    </section>
  )
}

export default function Seo() {
  const [report, setReport] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  async function load() {
    setBusy(true); setError('')
    try { setReport(await api.seo.audit()) } catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  useEffect(() => { load() }, [])
  const problems = report ? report.checks.filter((c) => c.count) : []
  return (
    <div className="seo-page">
      <PageHeader title="SEO та індексація" description="Що заважає сайту в Google — перевіряється автоматично на живих даних магазину."
        actions={<button className="btn ghost" onClick={load} disabled={busy}>{busy ? 'Перевіряємо…' : 'Перевірити знову'}</button>} />
      <ErrorBar error={error} />
      {!report && !error && <Loading />}
      {report && <>
        <div className="seo-summary">
          <div className={'card seo-score ' + (report.score >= 85 ? 'ok' : report.score >= 60 ? 'warn' : 'bad')}>
            <span className="seo-score-value">{report.score}</span>
            <span>з 100 · {problems.length ? `${problems.length} ${problems.length === 1 ? 'перевірка' : 'перевірки'} з зауваженнями` : 'зауважень немає'}</span>
          </div>
          <div className="card seo-index">
            <strong>У sitemap для Google</strong>
            <span>{report.sitemap.products} товарів · {report.sitemap.categories} категорій · {report.sitemap.subcategories} субкатегорій</span>
            {report.sitemap_url && <a href={report.sitemap_url} target="_blank" rel="noreferrer">{report.sitemap_url}</a>}
            <small className="faint">Додайте цю адресу в Search Console → Файли Sitemap один раз — далі Google перечитує її сам.</small>
          </div>
        </div>
        <div className="seo-checks">{report.checks.map((check) => <Check key={check.key} check={check} />)}</div>
      </>}
      <section className="card seo-auto">
        <h2>Що система робить сама</h2>
        <ul>{AUTOMATIC.map(([title, text]) => <li key={title}><strong>{title}.</strong> {text}</li>)}</ul>
      </section>
    </div>
  )
}
