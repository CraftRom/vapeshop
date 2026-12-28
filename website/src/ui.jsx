import { Suspense, lazy, useEffect, useRef, useState } from 'react'
import { Link, useRoute, usePageMeta } from './router.jsx'
import {
  accountStore, addToCart, ageStore, alertPhoneStore, alertsStore, api, availability, cartStore, categoryPath, drawerStore, favoritesStore, historyStore,
  plural, productPath, removeLine, searchProducts, setQty, toggleFavorite, uah, useCatalog, useConfig, useStore, MAX_QTY,
} from './core.js'
import { addAndShow, flyToLine, takeLastAdd, useBump, useLeaving, usePresence } from './motion.js'
import { SnowToggle } from './Snow.jsx'

// ------------------------------------------------------------------ іконки

const PATHS = {
  search: 'M11 4a7 7 0 1 0 4.4 12.4l4.1 4.1 1.4-1.4-4.1-4.1A7 7 0 0 0 11 4Zm0 2a5 5 0 1 1 0 10 5 5 0 0 1 0-10Z',
  bell: 'M6 16V11a6 6 0 1 1 12 0v5l2 2H4l2-2Zm4 4h4',
  heart: 'M12 20s-7-4.4-7-10a4 4 0 0 1 7-2.6A4 4 0 0 1 19 10c0 5.6-7 10-7 10Z',
  user: 'M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8Zm-7 8a7 7 0 0 1 14 0',
  bag: 'M6 8h12l-1 12H7L6 8Zm3 0V6a3 3 0 0 1 6 0v2',
  home: 'M4 11 12 4l8 7v9h-5v-6H9v6H4v-9Z',
  grid: 'M4 4h7v7H4zM13 4h7v7h-7zM4 13h7v7H4zM13 13h7v7h-7z',
  image: 'M4 5h16v14H4zM8 10a1.5 1.5 0 1 0 0-.01M20 16l-5-5-8 8',
  close: 'M6 6l12 12M18 6 6 18',
  chevron: 'M9 6l6 6-6 6',
  filter: 'M4 6h16M7 12h10M10 18h4',
  minus: 'M6 12h12', plus: 'M12 6v12M6 12h12',
  menu: 'M4 7h16M4 12h16M4 17h16',
  truck: 'M3 6h11v10H3zM14 9h4l3 3.5V16h-7M7 18.5a1.5 1.5 0 1 0 0-.01M17 18.5a1.5 1.5 0 1 0 0-.01',
  cash: 'M3 7h18v10H3zM12 12a2 2 0 1 0 0-.01M6.5 10v4M17.5 10v4',
  check: 'M12 3l7 3v5c0 4.5-3 8-7 10-4-2-7-5.5-7-10V6l7-3Zm-3.2 9 2.2 2.2 4.2-4.4',
}
export function Icon({ name, size = 20, filled = false }) {
  return (
    <svg className="icon" width={size} height={size} viewBox="0 0 24 24" aria-hidden="true" focusable="false"
      fill={filled ? 'currentColor' : 'none'} stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round">
      <path d={PATHS[name]} />
    </svg>
  )
}

// ------------------------------------------------------------------ дрібниці

export function Breadcrumbs({ items }) {
  return (
    <nav className="crumbs" aria-label="Навігаційний ланцюжок">
      <ol>
        <li><Link to="/">Головна</Link></li>
        {items.map((item, i) => (
          <li key={i}>{item.to && i < items.length - 1 ? <Link to={item.to}>{item.label}</Link> : <span aria-current="page">{item.label}</span>}</li>
        ))}
      </ol>
    </nav>
  )
}

// WebP-копії завантажених фото (бекенд image_variants): браузер бере найменшу,
// що вміщується, і телефон не тягне багатомегабайтний оригінал для картки.
// sizes повторюють сітку styles.css (колонки, відступи .wrap, поля картки й
// max-width 1440px): «25vw» без поправок давав 337px на 1350px-екрані, і
// браузер брав копію 640 для фото шириною 288px.
const WIDTHS = [320, 480, 640, 960, 1600]
const SIZES = {
  big: '(max-width: 900px) calc(100vw - 24px), min(calc(100vw - 512px), 930px)',
  thumb: '80px',
  wide: '(max-width: 560px) 100vw, (max-width: 900px) 50vw, 33vw',
  '': '(max-width: 900px) calc(50vw - 40px), (max-width: 1200px) calc(33vw - 50px), min(calc(25vw - 50px), 310px)',
}
export function responsive(src, className = '') {
  // /media/<імʼя> (старі) або /media/<папка>/<імʼя> — бекенд віддає WebP-копії обох.
  const media = String(src || '').match(/^\/media\/((?:(?:products|categories|blog|broadcasts|promo|site|other)\/)?[A-Za-z0-9_-]+\.(?:png|jpe?g|webp|gif))$/i)
  if (!media) return { src }
  const base = '/api/public/media/' + media[1]
  const kind = ['big', 'thumb', 'wide'].find((k) => className.split(' ').includes(k)) || ''
  return { src: base + '?w=960', srcSet: WIDTHS.map((w) => `${base}?w=${w} ${w}w`).join(', '), sizes: SIZES[kind] }
}

/** priority — фото першого екрана (LCP): без lazy й з fetchpriority=high. */
export function Photo({ src, alt, label = 'Фото товару', className = '', priority = false, width, height }) {
  const [broken, setBroken] = useState(false)
  if (!src || broken) {
    const name = alt || label
    return <div className={`photo placeholder ${className}`} {...(name ? { role: 'img', 'aria-label': name } : { 'aria-hidden': true })}><Icon name="image" size={26} />{label && <span>{label}</span>}</div>
  }
  // Справжні розміри знає лише сторінка товару; решті — пропорції рамки (.photo у styles.css).
  const size = width && height ? { width, height } : className.includes('wide') ? { width: 960, height: 540 } : { width: 960, height: 960 }
  return <div className={`photo ${className}`}><img {...responsive(src, className)} alt={alt || ''} {...size} {...(priority || className.includes('big') ? { loading: 'eager', fetchpriority: 'high' } : { loading: 'lazy' })} decoding="async" onError={() => setBroken(true)} /></div>
}

// page — порожній стан замість усієї сторінки (порожній кошик): заголовок стає <h1>,
// бо інакше на сторінці немає головного заголовка.
export function Empty({ icon = 'bag', title, text, action, page = false }) {
  const Heading = page ? 'h1' : 'h2'
  return (
    <section className={`card empty${page ? ' page-empty' : ''}`} aria-live="polite">
      <div className="empty-icon" aria-hidden="true"><Icon name={icon} size={26} /></div>
      <Heading>{title}</Heading>
      {text && <p className="muted">{text}</p>}
      {action}
    </section>
  )
}

export function ErrorState({ error, onRetry }) {
  return (
    <section className="card empty" role="alert">
      <div className="empty-icon code" aria-hidden="true">{error?.status >= 500 || !error?.status ? '500' : '!'}</div>
      <h2>Не вдалося завантажити сторінку</h2>
      <p className="muted">{error?.message || 'Повторіть спробу.'}</p>
      {onRetry && <button className="btn" onClick={onRetry}>Повторити</button>}
    </section>
  )
}

export function SkeletonGrid({ count = 8 }) {
  return (
    <div className="grid products" aria-busy="true" aria-label="Завантаження">
      {Array.from({ length: count }, (_, i) => (
        <div className="card product skeleton" key={i}><div className="photo sk" /><div className="sk line short" /><div className="sk line" /><div className="sk line mid" /></div>
      ))}
    </div>
  )
}

export function Qty({ value, max = MAX_QTY, onChange, label }) {
  return (
    <div className="qty" role="group" aria-label={`Кількість: ${label}`}>
      <button type="button" onClick={() => onChange(value - 1)} disabled={value <= 1} aria-label="Зменшити кількість"><Icon name="minus" size={16} /></button>
      <output aria-live="polite">{value}</output>
      <button type="button" onClick={() => onChange(value + 1)} disabled={value >= Math.min(max, MAX_QTY)} aria-label="Збільшити кількість"><Icon name="plus" size={16} /></button>
    </div>
  )
}

const SAFE_URL = /^(https?:\/\/|\/(?!\/)|#|mailto:|tel:)/i
const BLOCK_START = /^\s*([-*+]\s|\d+[.)]\s|#{1,6}\s|>|\|)/

/** Одинарний Enter у тексті з панелі — новий рядок, як у редакторі, а не пробіл (Markdown). */
export function softBreaks(text) {
  return String(text || '').replace(/\r/g, '').split('\n').map((line, i, lines) => {
    const next = lines[i + 1]
    if (next === undefined || !line.trim() || !next.trim()) return line
    if (BLOCK_START.test(line) || BLOCK_START.test(next) || /^#{1,6}\s/.test(line)) return line
    return line.replace(/\s*$/, '') + '  '
  }).join('\n')
}

// react-markdown з парсером — третина стартового JS, а потрібен лише описам і статтям:
// вантажимо окремим шматком. Поки він їде, текст показується простими абзацами,
// тож читати можна одразу, а висота блоку майже не змінюється.
export const loadMarkdown = () => import('react-markdown')
// Шматок не завантажився (мережа, старий деплой) — лишаємо простий текст замість падіння сторінки.
const Markdown = lazy(() => loadMarkdown().catch(() => ({ default: ({ children }) => <PlainText text={children} /> })))

function PlainText({ text }) {
  return String(text || '').split(/\n{2,}/).filter((part) => part.trim())
    .map((part, i) => <p key={i}>{part.replace(/^\s*(#{1,6}|[-*+]|\d+[.)]|>)\s+/gm, '').replace(/[*_`]+/g, '')}</p>)
}

/**
 * «**Email: **адреса» → «**Email:** адреса» (tidy_bold у backend/shop/services/seo_text.py).
 * Зірочки з пробілом усередині за CommonMark не жирний текст: сторінка показувала сирі «**».
 */
export function tidyBold(text) {
  return String(text || '').split('\n').map((line) => ((line.split('**').length - 1) % 2 ? line
    : line.replace(/\*\*([^*]+?)\*\*(?=([\p{L}\p{N}_]?))/gu, (whole, inner, next) => {
      const core = inner.trim()
      if (!core) return whole
      const tail = /\s$/.test(inner) || (next && /[:.,;!?)»]$/.test(core)) ? ' ' : ''
      return `${/^\s/.test(inner) ? ' ' : ''}**${core}**${tail}`
    }))).join('\n')
}

export function Text({ children, breaks = false, className = '' }) {
  const source = tidyBold(breaks ? softBreaks(children) : children)
  return (
    <div className={('prose ' + className).trim()}>
      <Suspense fallback={<PlainText text={children} />}>
        <Markdown skipHtml urlTransform={(url) => (SAFE_URL.test(url) ? url : '')}
          components={{ a: ({ href, children: inner }) => href?.startsWith('/') ? <Link to={href}>{inner}</Link> : <a href={href} target="_blank" rel="noopener noreferrer">{inner}</a>,
            // Заголовок сторінки один: «# …» у тексті з панелі показуємо як h2.
            h1: ({ children: inner }) => <h2 id={headingId(inner)}>{inner}</h2>,
            h2: ({ children: inner }) => <h2 id={headingId(inner)}>{inner}</h2> }}>
          {source}
        </Markdown>
      </Suspense>
    </div>
  )
}
export const headingId = (inner) => 'h-' + String(Array.isArray(inner) ? inner.join('') : inner).toLowerCase().replace(/[^a-zа-яіїєґ0-9]+/gi, '-').replace(/^-|-$/g, '').slice(0, 50)

/**
 * Довгий SEO-текст категорії: під товарами, згорнутий до кількох абзаців
 * з кнопкою «Читати повністю» (як у Rozetka, Prom, Epicentr). Повний текст
 * лишається в DOM — пошуковики бачать його цілком.
 */
export function ReadMore({ title, text, id = 'category-text' }) {
  const box = useRef(null)
  const [open, setOpen] = useState(false)
  const [long, setLong] = useState(false)
  useEffect(() => {
    const el = box.current
    if (!el) return
    const measure = () => setLong(el.scrollHeight > 320)
    measure()
    if (typeof ResizeObserver === 'undefined') return
    const watcher = new ResizeObserver(measure)
    watcher.observe(el)
    return () => watcher.disconnect()
  }, [text])
  if (!String(text || '').trim()) return null
  return (
    <section className="card seo-text" aria-labelledby={id}>
      {title && <h2 id={id}>{title}</h2>}
      <div ref={box} id={id + '-body'} className={'seo-text-body' + (long && !open ? ' clamped' : '')}>
        <Text breaks>{text}</Text>
      </div>
      {long && <button type="button" className="link-btn seo-text-toggle" aria-expanded={open} aria-controls={id + '-body'} onClick={() => setOpen(!open)}>
        {open ? 'Згорнути' : 'Читати повністю'} <Icon name="chevron" size={16} />
      </button>}
    </section>
  )
}

// ------------------------------------------------------------------ надходження

/** Номер для показу: +380671234567 → 067 123 45 67. */
const localPhone = (value) => {
  const d = String(value || '').replace(/\D/g, '').replace(/^380/, '0')
  return d.length === 10 ? `${d.slice(0, 3)} ${d.slice(3, 6)} ${d.slice(6, 8)} ${d.slice(8)}` : value || ''
}

/**
 * «Повідомити, коли зʼявиться» замість неактивної кнопки «Немає».
 * Покупець із привʼязаним Telegram підписується одним натисканням;
 * інакше лишає телефон — менеджер отримає його в панелі.
 */
let alertsSynced = null
/** Список очікування з сервера — один запит на завантаження сторінки. */
function syncAlerts() {
  alertsSynced ??= api('/api/web/stock-alerts').then((data) => alertsStore.set(data.product_ids || [])).catch(() => { alertsSynced = null })
  return alertsSynced
}

export function StockAlert({ product, autoOpen = false }) {
  const alerts = useStore(alertsStore)
  const account = useStore(accountStore)
  const savedPhone = useStore(alertPhoneStore)
  const [open, setOpen] = useState(autoOpen)
  const [phone, setPhone] = useState(savedPhone)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [done, setDone] = useState('')
  const input = useRef(null)
  const waiting = alerts.includes(product.id)
  const telegram = Boolean(account?.telegram_linked)
  useEffect(() => { syncAlerts() }, [])
  useEffect(() => { if (open && !telegram) input.current?.focus() }, [open, telegram])
  async function subscribe(event) {
    event?.preventDefault()
    if (busy) return
    setBusy(true); setError('')
    try {
      const result = await api('/api/web/stock-alerts', { method: 'POST', body: { product_id: product.id, phone: phone.trim() || null } })
      alertsStore.set((ids) => [product.id, ...ids.filter((id) => id !== product.id)].slice(0, 50))
      if (phone.trim()) alertPhoneStore.set(phone.trim())
      setDone(result.telegram ? 'Напишемо вам у Telegram, щойно товар зʼявиться.' : `Повідомимо за номером ${localPhone(result.phone)}, щойно товар зʼявиться.`)
      setOpen(false)
    } catch (err) {
      setError(err.message)
    } finally { setBusy(false) }
  }
  async function cancel() {
    setBusy(true); setError('')
    try {
      await api(`/api/web/stock-alerts/${product.id}`, { method: 'DELETE' })
      alertsStore.set((ids) => ids.filter((id) => id !== product.id))
      setDone('')
    } catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  if (waiting) {
    return (
      <div className="stock-alert is-on" role="status">
        <p><Icon name="bell" size={18} /> {done || 'Ви в списку очікування. Повідомимо, щойно товар зʼявиться.'}</p>
        <button type="button" className="link-btn muted" onClick={cancel} disabled={busy}>Більше не чекаю</button>
        {error && <p className="error" role="alert">{error}</p>}
      </div>
    )
  }
  if (!open) {
    return (
      <div className="stock-alert">
        <button type="button" className="btn primary block" onClick={() => (telegram ? subscribe() : setOpen(true))} disabled={busy}>
          <Icon name="bell" size={18} /> Повідомити про надходження
        </button>
        {error && <p className="error" role="alert">{error}</p>}
      </div>
    )
  }
  return (
    <form className="stock-alert" onSubmit={subscribe}>
      <label htmlFor={`alert-phone-${product.id}`}>Телефон для повідомлення</label>
      <div className="stock-alert-row">
        <input ref={input} id={`alert-phone-${product.id}`} type="tel" inputMode="tel" autoComplete="tel" placeholder="067 123 45 67"
          value={phone} onChange={(e) => setPhone(e.target.value.replace(/[^\d+\s()-]/g, '').slice(0, 20))} required aria-invalid={Boolean(error) || undefined} />
        <button className="btn primary" type="submit" disabled={busy || phone.replace(/\D/g, '').length < 9}>{busy ? 'Зберігаємо…' : 'Повідомити'}</button>
      </div>
      <p className="fine">Зателефонуємо або напишемо, щойно позиція зʼявиться. Привʼяжіть Telegram у <Link to="/profile">профілі</Link> — і повідомлення прийде туди автоматично.</p>
      {error && <p className="error" role="alert">{error}</p>}
    </form>
  )
}

export const reviewsWord = (n) => plural(n, 'відгук', 'відгуки', 'відгуків')

/** Зірки лише для показу: значення читається скрінрідером як текст. */
export function Stars({ value, size = 16 }) {
  const fill = Math.max(0, Math.min(5, Number(value) || 0)) * 20
  return (
    <span className="stars" style={{ '--fill': `${fill}%`, '--size': `${size}px` }} role="img" aria-label={`Оцінка ${Number(value).toLocaleString('uk-UA')} з 5`}>
      <span aria-hidden="true">★★★★★</span>
    </span>
  )
}

// ------------------------------------------------------------------ картки

// data-nosnippet: Google складав сніпет головної з підписів картки («В наявностіАкція. 299 грн400 грн. У кошик»).
export function ProductCard({ product, onAdd, priority = false }) {
  const favorites = useStore(favoritesStore)
  const alerts = useStore(alertsStore)
  const liked = favorites.includes(product.id)
  const stock = availability(product)
  return (
    <article className="card product">
      <Link to={productPath(product)} className="product-link">
        <Photo src={product.photo} alt={product.image_alt || product.name} priority={priority} />
        <span className="meta">{[product.subcategory_name || product.category_name, product.sku].filter(Boolean).join(' · ')}</span>
        <h3>{product.name}</h3>
      </Link>
      <span className={`stock ${stock.tone}`} data-nosnippet>{stock.label}</span>
      {(product.is_new || product.is_sale) && <span className="badges" data-nosnippet>{product.is_new && <b className="badge">Новинка</b>}{product.is_sale && <b className="badge sale">Акція</b>}</span>}
      <div className="product-foot" data-nosnippet>
        <p className="price">{uah(product.price)}{product.old_price && <s>{uah(product.old_price)}</s>}</p>
        <div className="product-actions">
          <button type="button" className={`icon-btn ${liked ? 'on' : ''}`} aria-pressed={liked} aria-label={liked ? `Прибрати «${product.name}» з обраного` : `Додати «${product.name}» в обране`} onClick={() => toggleFavorite(product.id)}>
            <Icon name="heart" filled={liked} />
          </button>
          {product.stock > 0 ? (
            <button type="button" className="btn small primary" onClick={(event) => { if (onAdd) { addToCart(product); onAdd(product) } else addAndShow(product, 1, event.currentTarget) }}>
              У кошик<span className="sr-only"> — {product.name}</span>
            </button>
          ) : (
            <Link to={productPath(product) + '?notify=1'} className="btn small notify-btn" title="Повідомити, коли зʼявиться">
              <Icon name="bell" size={16} />{alerts.includes(product.id) ? 'Чекаю' : 'Повідомити'}<span className="sr-only"> про надходження — {product.name}</span>
            </Link>
          )}
        </div>
      </div>
    </article>
  )
}

/** priority — скільки перших карток вантажити одразу (перший ряд сітки на першому екрані). */
export function ProductGrid({ products, priority = 0, aside = false }) {
  // aside — добірка на сторінці про інше (головна, «Схожі позиції»): її текст не для сніпета цієї сторінки.
  return <div className="grid products" data-nosnippet={aside ? '' : undefined}>{products.map((p, i) => <ProductCard key={p.id} product={p} priority={i < priority} />)}</div>
}

/** cover — товар категорії, чиє фото стає її значком (categoryCovers у core.js); без фото — перша літера. */
export function CategoryTile({ category, cover }) {
  const [broken, setBroken] = useState(false)
  const photo = cover?.photo && !broken ? responsive(cover.photo, 'thumb') : null
  return (
    <Link to={categoryPath(category)} className="card category">
      {photo
        ? <span className="category-mark photo-mark" aria-hidden="true"><img {...photo} alt="" width="80" height="80" loading="lazy" decoding="async" onError={() => setBroken(true)} /></span>
        : <span className="category-mark" aria-hidden="true">{category.name.slice(0, 1)}</span>}
      <span className="category-name">{category.name}</span>
      <span className="meta">{category.count} {category.count === 1 ? 'позиція' : category.count > 1 && category.count < 5 ? 'позиції' : 'позицій'}</span>
    </Link>
  )
}

// ------------------------------------------------------------------ шапка

function SearchBox({ compact = false }) {
  const { go, params, path } = useRoute()
  const [q, setQ] = useState(path === '/search' ? params.get('q') || '' : '')
  const [open, setOpen] = useState(false)
  const catalog = useCatalog()
  const history = useStore(historyStore)
  const hits = q.trim().length >= 2 && catalog.data ? searchProducts(catalog.data.products, q).slice(0, 6) : []
  const listId = compact ? 'search-suggest-m' : 'search-suggest'
  useEffect(() => { if (path === '/search') setQ(params.get('q') || '') }, [path, params.get('q')])
  function submit(event) {
    event.preventDefault()
    setOpen(false)
    go(`/search?q=${encodeURIComponent(q.trim())}`)
  }
  const showHistory = open && !q.trim() && history.length > 0
  return (
    <form className={`search ${compact ? 'compact' : ''}`} role="search" aria-label="Пошук у каталозі" onSubmit={submit} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false) }}>
      <Icon name="search" size={18} />
      <label className="sr-only" htmlFor={listId + '-input'}>Пошук у каталозі</label>
      <input id={listId + '-input'} type="search" placeholder="Пошук у каталозі" value={q} autoComplete="off"
        onChange={(e) => { setQ(e.target.value); setOpen(true) }} onFocus={() => setOpen(true)}
        role="combobox" aria-autocomplete="list" aria-expanded={open && (hits.length > 0 || showHistory)} aria-controls={listId} />
      {open && (hits.length > 0 || showHistory) && (
        <div className="suggest" id={listId} role="group" aria-label="Підказки пошуку">
          {showHistory && <p className="suggest-title">Нещодавно шукали</p>}
          {showHistory && history.map((term) => <Link key={term} to={`/search?q=${encodeURIComponent(term)}`} onClick={() => setOpen(false)}>{term}</Link>)}
          {hits.map((p) => (
            <Link key={p.id} to={productPath(p)} onClick={() => setOpen(false)}><span>{p.name}</span><span className="muted">{uah(p.price)}</span></Link>
          ))}
        </div>
      )}
    </form>
  )
}

// Розділи довідки: однакові для меню на телефоні й рядка розділів на комп'ютері.
function infoLinks(config) {
  return [
    ...(config.data?.blog_enabled !== false ? [['/blog', 'Блог']] : []),
    ['/delivery', 'Доставка'], ['/payment', 'Оплата'], ['/returns', 'Повернення'], ['/contacts', 'Контакти'], ['/about', 'Про магазин'],
  ]
}

/** Меню на телефоні: на весь екран під шапкою, великі рядки під палець, спершу категорії. */
function MobileMenu({ onClose }) {
  const config = useConfig()
  const catalog = useCatalog()
  const favorites = useStore(favoritesStore)
  const categories = (catalog.data?.categories || []).filter((c) => c.count > 0).slice(0, 12)
  useEffect(() => {
    const key = (event) => { if (event.key === 'Escape') onClose() }
    document.addEventListener('keydown', key)
    document.documentElement.classList.add('menu-open')
    return () => { document.removeEventListener('keydown', key); document.documentElement.classList.remove('menu-open') }
  }, [])
  return (
    <nav id="mobile-menu" className="mobile-menu" aria-label="Меню">
      <p className="menu-title">Каталог</p>
      <Link to="/catalog" onClick={onClose}><span>Усі товари</span><Icon name="chevron" size={18} /></Link>
      {categories.map((c) => (
        <Link key={c.id} to={categoryPath(c)} onClick={onClose}><span>{c.name}</span><span className="menu-count">{c.count}<Icon name="chevron" size={18} /></span></Link>
      ))}
      <p className="menu-title">Покупцям</p>
      <Link to="/favorites" onClick={onClose}><span>Обране</span><span className="menu-count">{favorites.length > 0 && favorites.length}<Icon name="chevron" size={18} /></span></Link>
      {infoLinks(config).map(([to, label]) => <Link key={to} to={to} onClick={onClose}><span>{label}</span><Icon name="chevron" size={18} /></Link>)}
      <p className="fine">{config.data?.min_age || 18}+ · продаж лише повнолітнім</p>
    </nav>
  )
}

export function Header() {
  const config = useConfig()
  const { path } = useRoute()
  const siteName = config.data?.shop_name || 'Vaporka'
  const cart = useStore(cartStore)
  const favorites = useStore(favoritesStore)
  const [menu, setMenu] = useState(false)
  useEffect(() => { setMenu(false) }, [path])
  const count = cart.reduce((sum, l) => sum + l.qty, 0)
  const bump = useBump(count)
  return (
    <header className="site-header">
      <a className="skip" href="#main">Перейти до вмісту</a>
      <div className="wrap header-row">
        <button type="button" className="icon-btn menu-btn" aria-expanded={menu} aria-controls="mobile-menu" aria-label={menu ? 'Закрити меню' : 'Відкрити меню'} onClick={() => setMenu(!menu)}>
          <Icon name={menu ? 'close' : 'menu'} size={24} />
        </button>
        {/* Назва посилання — це видимий текст плюс прихована підказка, без aria-label (WCAG 2.5.3
            «Мітка в назві»): голосова команда «натисни Vaporka» має знаходити посилання. */}
        <Link to="/" className="logo">{siteName}<span className="sr-only"> </span><sup>18+</sup><span className="sr-only"> — на головну</span></Link>
        <div className="header-search"><SearchBox /></div>
        <nav className="header-links" aria-label="Особисте">
          <Link to="/favorites">Обране{favorites.length > 0 && <span className="count" aria-label={`${favorites.length} в обраному`}>{favorites.length}</span>}</Link>
          <Link to="/profile">Профіль</Link>
          <button type="button" className="link-btn" onClick={() => drawerStore.set(true)} aria-haspopup="dialog">
            Кошик{count > 0 && <span className={`count${bump ? ' bump' : ''}`}>{count}<span className="sr-only"> {count === 1 ? 'товар' : 'товарів'}</span></span>}
          </button>
        </nav>
      </div>
      <div className="wrap mobile-search"><SearchBox compact /></div>
      <nav className="wrap main-nav" aria-label="Розділи">
        <Link to="/catalog">Каталог</Link>
        {infoLinks(config).filter(([to]) => to !== '/returns').map(([to, label]) => <Link key={to} to={to}>{label}</Link>)}
      </nav>
      {menu && <MobileMenu onClose={() => setMenu(false)} />}
    </header>
  )
}

export function Footer() {
  const config = useConfig()
  const name = config.data?.shop_name || 'Vaporka'
  const c = config.data?.contacts || {}
  const age = config.data?.min_age || 18
  return (
    <footer className="site-footer">
      <div className="wrap footer-grid">
        <div className="footer-brand">
          <strong className="footer-logo">{name}</strong>
          <p className="muted">Оригінальна продукція з доставкою Новою поштою по Україні.</p>
          <p className="footer-age">{age}+ · продаж лише повнолітнім</p>
        </div>
        <nav aria-label="Покупцям">
          <h2 className="footer-title">Покупцям</h2>
          <Link to="/delivery">Доставка</Link>
          <Link to="/payment">Оплата</Link>
          <Link to="/returns">Повернення</Link>
          <Link to="/about">Про магазин</Link>
        </nav>
        <nav aria-label="Документи">
          <h2 className="footer-title">Документи</h2>
          <Link to="/offer">Оферта</Link>
          <Link to="/terms">Умови</Link>
          <Link to="/privacy">Конфіденційність</Link>
        </nav>
        <div className="footer-contacts">
          <h2 className="footer-title">Контакти</h2>
          {c.phone && <a href={`tel:${c.phone.replace(/[^+\d]/g, '')}`}>{c.phone}</a>}
          {c.email && <a href={`mailto:${c.email}`}>{c.email}</a>}
          {c.bot && <a href={c.bot} target="_blank" rel="noopener noreferrer">Telegram</a>}
          {(c.hours_lines || (c.hours ? [c.hours] : [])).map((line) => <span key={line} className="muted">{line}</span>)}
          <Link to="/contacts">Усі контакти</Link>
        </div>
      </div>
      <div className="wrap footer-bottom">
        <span className="muted">© {new Date().getFullYear()} {name}</span>
        <SnowToggle />
      </div>
    </footer>
  )
}

export function BottomNav() {
  const cart = useStore(cartStore)
  const favorites = useStore(favoritesStore)
  const { path } = useRoute()
  const count = cart.reduce((sum, l) => sum + l.qty, 0)
  const bump = useBump(count)
  // На оформленні — без зайвих виходів: шапка й крихти лишаються, нижня панель ні.
  if (path === '/checkout') return null
  return (
    <nav className="bottom-nav" aria-label="Швидка навігація">
      <Link to="/"><Icon name="home" size={24} /><span>Головна</span></Link>
      <Link to="/catalog"><Icon name="grid" size={24} /><span>Каталог</span></Link>
      <Link to="/favorites"><Icon name="heart" size={24} /><span>Обране</span>{favorites.length > 0 && <b className="dot" aria-label={`${favorites.length} в обраному`}>{favorites.length}</b>}</Link>
      <Link to="/cart"><Icon name="bag" size={24} /><span>Кошик</span>{count > 0 && <b className={`dot${bump ? ' bump' : ''}`} aria-label={`${count} у кошику`}>{count}</b>}</Link>
      <Link to="/profile"><Icon name="user" size={24} /><span>Профіль</span></Link>
    </nav>
  )
}

// ------------------------------------------------------------------ діалоги

function useDialog(open, onClose) {
  const ref = useRef(null)
  useEffect(() => {
    if (!open) return
    const previous = document.activeElement
    const node = ref.current
    node?.querySelector('[data-autofocus], button, a, input')?.focus()
    const key = (event) => {
      if (event.key === 'Escape' && onClose) onClose()
      if (event.key !== 'Tab' || !node) return
      const items = [...node.querySelectorAll('a[href], button:not([disabled]), input, select, textarea')]
      if (!items.length) return
      const first = items[0], last = items[items.length - 1]
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus() }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus() }
    }
    document.addEventListener('keydown', key)
    document.body.classList.add('locked')
    return () => { document.removeEventListener('keydown', key); document.body.classList.remove('locked'); previous?.focus?.() }
  }, [open])
  return ref
}

export function MiniCart() {
  const open = useStore(drawerStore)
  const cart = useStore(cartStore)
  const catalog = useCatalog()
  const config = useConfig()
  const { go } = useRoute()
  const close = () => drawerStore.set(false)
  const ref = useDialog(open, close)
  const { mounted, leaving } = usePresence(open)
  const [removing, remove] = useLeaving(removeLine)
  const [added, setAdded] = useState(null)
  // Відкрили додаванням товару: копія фото летить у його рядок, рядок підсвічується.
  useEffect(() => {
    if (!open) return
    const add = takeLastAdd()
    setAdded(add?.id ?? null)
    return flyToLine(add, ref.current)
  }, [open])
  if (!mounted) return null
  const byId = new Map((catalog.data?.products || []).map((p) => [p.id, p]))
  const subtotal = cart.reduce((sum, l) => sum + Number(byId.get(l.product_id)?.price ?? l.price ?? 0) * l.qty, 0)
  const count = cart.reduce((sum, l) => sum + l.qty, 0)
  return (
    <div className={`overlay drawer-overlay${leaving ? ' leaving' : ''}`} onMouseDown={(e) => e.target === e.currentTarget && close()}>
      <aside className="drawer" role="dialog" aria-modal="true" aria-labelledby="drawer-title" ref={ref}>
        <div className="drawer-head">
          <h2 id="drawer-title">Кошик · {count}</h2>
          <button type="button" className="icon-btn" onClick={close} aria-label="Закрити кошик" data-autofocus><Icon name="close" /></button>
        </div>
        {cart.length === 0 ? (
          <div className="drawer-empty"><p className="muted">У кошику ще немає позицій.</p><button className="btn" onClick={() => { close(); go('/catalog') }}>До каталогу</button></div>
        ) : (
          <>
            <ul className="lines">
              {cart.map((line, index) => {
                const p = byId.get(line.product_id)
                const state = removing.has(line.product_id) ? ' leaving' : line.product_id === added ? ' added' : ''
                return (
                  <li key={line.product_id} className={`line${state}`} data-line={line.product_id} style={{ '--i': index }}>
                    <Photo src={p?.photo} alt="" className="thumb" label="" />
                    <div className="line-main">
                      <strong>{p?.name || line.name || 'Товар'}</strong>
                      <span className="meta">{[p?.subcategory_name || p?.category_name, p?.sku].filter(Boolean).join(' · ')}</span>
                      <Qty value={line.qty} max={p?.stock || MAX_QTY} label={p?.name || ''} onChange={(qty) => setQty(line.product_id, qty)} />
                    </div>
                    <div className="line-side">
                      <strong>{uah(Number(p?.price ?? line.price) * line.qty)}</strong>
                      <button type="button" className="link-btn muted" onClick={() => remove(line.product_id)}>Видалити<span className="sr-only"> {p?.name}</span></button>
                    </div>
                  </li>
                )
              })}
            </ul>
            <div className="summary card">
              <h3>Підсумок</h3>
              <dl>
                <div><dt>Товари</dt><dd>{uah(subtotal)}</dd></div>
                <div><dt>Доставка</dt><dd>{config.data ? `від ${config.data.delivery.cost_from} грн, за тарифами` : 'уточнюється'}</dd></div>
                <div><dt>Комісія</dt><dd>за умовами оплати</dd></div>
              </dl>
              <button className="btn primary block" onClick={() => { close(); go('/checkout') }}>Оформити замовлення</button>
              <button className="btn block" onClick={() => { close(); go('/cart') }}>Перейти до кошика</button>
            </div>
          </>
        )}
      </aside>
    </div>
  )
}

export function AgeGate() {
  const confirmed = useStore(ageStore)
  const config = useConfig()
  const required = config.data ? config.data.age_gate : false
  const open = required && !confirmed
  const ref = useDialog(open, null)
  if (!open) return null
  const age = config.data.min_age || 18
  return (
    <div className="overlay center">
      <section className="age card" role="dialog" aria-modal="true" aria-labelledby="age-title" aria-describedby="age-text" ref={ref}>
        <div className="empty-icon code" aria-hidden="true">{age}+</div>
        <h2 id="age-title">Вікове обмеження</h2>
        <p id="age-text" className="muted">Сайт містить інформацію про продукцію для повнолітніх. Підтвердьте, що вам виповнилося {age} років.</p>
        <button className="btn primary block" data-autofocus onClick={() => ageStore.set(true)}>Мені є {age} років</button>
        <a className="btn block" href="https://www.google.com/">Покинути сайт</a>
        <p className="fine">Самодекларація не замінює перевірки віку під час отримання замовлення.</p>
      </section>
    </div>
  )
}

// ------------------------------------------------------------------ системні стани (у стартовому шматку: потрібні будь-якій сторінці)

export function NotFound() {
  usePageMeta('Сторінку не знайдено')
  return <Empty page icon="search" title="Сторінку не знайдено" text="Перевірте адресу або поверніться на головну." action={<Link className="btn" to="/">На головну</Link>} />
}

export function Maintenance() {
  usePageMeta('Технічні роботи')
  return <Empty page icon="grid" title="Технічні роботи" text="Сервіс тимчасово недоступний. Спробуйте за кілька хвилин." action={<button className="btn" onClick={() => location.reload()}>Оновити</button>} />
}
