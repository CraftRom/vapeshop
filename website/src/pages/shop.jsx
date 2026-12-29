import { Fragment, Suspense, lazy, useEffect, useMemo, useRef, useState } from 'react'
import { track } from '../funnel.js'
import { RatingLine, similarProducts, useReviews } from '../rating.jsx'
// Відгуки й «З цим купують» — нижче першого екрана; якщо шматок не завантажився, блок просто не показується.
const AlsoBought = lazy(() => import('../growth.jsx').then((m) => ({ default: m.AlsoBought }), () => ({ default: () => null })))
const Companions = lazy(() => import('../growth.jsx').then((m) => ({ default: m.Companions }), () => ({ default: () => null })))
const Reviews = lazy(() => import('../growth.jsx').then((m) => ({ default: m.Reviews }), () => ({ default: () => null })))
import { Link, useRoute, usePageMeta } from '../router.jsx'
import {
  availability, categoryCovers, categoryPath, subcategoryPath, favoritesStore, historyStore, idFrom, plural, rememberSearch,
  searchProducts, tabStorage, toggleFavorite, uah, useCatalog, useConfig, useLoad, useStore, api, date,
} from '../core.js'
import { Breadcrumbs, CategoryTile, Empty, ErrorState, Icon, NotFound, Photo, ProductGrid, ReadMore, SkeletonGrid, StockAlert, Text, responsive } from '../ui.jsx'
import { addAndShow } from '../motion.js'

// ------------------------------------------------------------------ головна

// Скільки плиток категорій малювати заглушкою: стільки, скільки було минулого разу
// (за замовчуванням 4, як на сайті зараз). Інакше 6 сірих плиток змінювались на 4 справжні,
// сітка ставала на ряд нижчою, і все нижче підскакувало (CLS).
const homeCategories = {
  key: 'vapora.home-categories',
  read() { try { return Math.min(12, Math.max(1, Number(localStorage.getItem(this.key)) || 4)) } catch { return 4 } },
  write(count) { try { if (count > 0) localStorage.setItem(this.key, String(count)) } catch { /* приватний режим */ } },
}

export function Home() {
  const catalog = useCatalog()
  const config = useConfig()
  // Вимкнений у панелі блог не запитуємо зовсім (сервер однаково віддасть 404).
  const blogOn = config.data ? config.data.blog_enabled !== false : null
  const blog = useLoad(() => blogOn ? api('/api/public/blog?limit=3') : Promise.resolve(null), [blogOn])
  usePageMeta(null, config.data?.hero_text)
  const products = catalog.data?.products || []
  // Асортимент: спершу новинки й акції, потім решта — як у вітрині Mini App.
  const shownCategories = catalog.data ? catalog.data.categories.filter((c) => c.count > 0).slice(0, 12).length : 0
  useEffect(() => { if (catalog.data) homeCategories.write(shownCategories) }, [catalog.data, shownCategories])
  const featured = useMemo(() => [...products].sort((a, b) => (b.is_new + b.is_sale) - (a.is_new + a.is_sale)).filter((p) => p.stock > 0).slice(0, 8), [products])
  const covers = useMemo(() => categoryCovers(catalog.data), [catalog.data])
  return (
    <>
      <Hero config={config.data} products={products} featured={featured} ready={Boolean(catalog.data)} />
      <section aria-labelledby="home-categories">
        <div className="section-head"><h2 id="home-categories">Категорії</h2><Link to="/catalog">Усі <Icon name="chevron" size={16} /></Link></div>
        {catalog.error ? <ErrorState error={catalog.error} onRetry={catalog.reload} /> : !catalog.data ? <div className="grid categories">{Array.from({ length: homeCategories.read() }, (_, i) => <div key={i} className="card category skeleton"><div className="sk line" /></div>)}</div>
          : <div className="grid categories">{catalog.data.categories.filter((c) => c.count > 0).slice(0, 12).map((c) => <CategoryTile key={c.id} category={c} cover={covers.get(c.id)} />)}</div>}
      </section>
      <section aria-labelledby="home-products">
        <div className="section-head"><h2 id="home-products">Асортимент</h2><Link to="/catalog">Увесь каталог <Icon name="chevron" size={16} /></Link></div>
        {catalog.data ? (featured.length ? <ProductGrid products={featured} priority={4} aside /> : <Empty title="Каталог оновлюється" text="Позиції зʼявляться найближчим часом." />) : !catalog.error && <SkeletonGrid count={4} />}
      </section>
      {blog.data?.items?.length > 0 && (
        <section aria-labelledby="home-blog">
          <div className="section-head"><h2 id="home-blog">Інформація</h2><Link to="/blog">Блог <Icon name="chevron" size={16} /></Link></div>
          <div className="grid posts">{blog.data.items.map((post) => <PostCard key={post.id} post={post} />)}</div>
        </section>
      )}
    </>
  )
}

/** Перший екран: пропозиція магазину (заголовок і текст — з налаштувань «Сайт»), три факти
 *  з налаштувань і каталогу та колаж зі справжніх фото товарів замість назви на сірому тлі.
 *  Кожен рядок має місце й до завантаження даних, тож нічого не підстрибує (CLS). */
function Hero({ config, products, featured, ready }) {
  const delivery = config?.delivery
  const inStock = products.filter((p) => p.stock > 0).length
  const shots = featured.filter((p) => p.photo).slice(0, 3)
  return (
    <section className="card hero">
      <div>
        <p className="eyebrow">{config?.shop_name || 'Vaporka'} · {config?.min_age || 18}+</p>
        <h1>{config?.hero_title || 'Каталог магазину Vaporka'}</h1>
        <p className="muted">{config?.hero_text || 'Огляд доступних розділів та інформація про магазин.'}</p>
        <ul className="hero-perks">
          <li><Icon name="truck" size={20} /><span>{delivery?.courier_enabled && !delivery?.novaposhta_enabled ? 'Курʼєрська доставка' : 'Нова пошта по Україні'}{delivery?.days ? `: ${delivery.days}` : ''}</span></li>
          <li><Icon name="cash" size={20} /><span>Оплата при отриманні або на картку</span></li>
          <li><Icon name="check" size={20} /><span>{ready && inStock ? `${inStock} ${plural(inStock, 'позиція', 'позиції', 'позицій')} у наявності` : 'Актуальна наявність'}</span></li>
        </ul>
        <div className="hero-actions"><Link className="btn primary" to="/catalog">Перейти до каталогу</Link><Link className="btn" to="/delivery">Доставка й оплата</Link></div>
      </div>
      <div className={`hero-art${shots.length ? ' shots' : ''}`} aria-hidden="true">
        {shots.length ? shots.map((p) => <HeroShot key={p.id} product={p} />) : <span>{config?.shop_name || 'Vaporka'}</span>}
      </div>
    </section>
  )
}

function HeroShot({ product }) {
  const [broken, setBroken] = useState(false)
  if (broken) return null
  // lazy: на телефоні колаж прихований (display: none), і фото тоді не завантажуються зовсім.
  return <div className="shot"><img {...responsive(product.photo, 'thumb')} sizes="240px" alt="" width="240" height="240" loading="lazy" decoding="async" onError={() => setBroken(true)} /></div>
}

export function PostCard({ post }) {
  return (
    <Link to={`/blog/${post.slug}`} className="card post">
      <Photo src={post.cover_url} alt={post.cover_alt} label="Обкладинка" className="wide" />
      <span className="meta">{[post.rubric, date(post.published_at)].filter(Boolean).join(' · ')}</span>
      <h3>{post.title}</h3>
      {post.excerpt && <p className="muted">{post.excerpt}</p>}
    </Link>
  )
}

// ------------------------------------------------------------------ каталог

export function Catalog() {
  const catalog = useCatalog()
  const { params } = useRoute()
  usePageMeta('Каталог', 'Категорії та всі позиції магазину Vaporka')
  const covers = useMemo(() => categoryCovers(catalog.data), [catalog.data])
  if (catalog.data && !pageExists(params, catalog.data.products.length)) return <NotFound />
  return (
    <>
      <Breadcrumbs items={[{ label: 'Каталог' }]} />
      <h1>Каталог</h1>
      {catalog.error ? <ErrorState error={catalog.error} onRetry={catalog.reload} /> : !catalog.data ? <SkeletonGrid /> : (
        <>
          <div className="grid categories">{catalog.data.categories.filter((c) => c.count > 0).map((c) => <CategoryTile key={c.id} category={c} cover={covers.get(c.id)} />)}</div>
          <Listing title="Усі позиції" products={catalog.data.products} subcategories={[]} paged />
        </>
      )}
    </>
  )
}

/** Товари категорії: прямо в ній або через її субкатегорію (категорію в товарі можна не вказувати). */
export function inCategory(products, subcategories, id) {
  const children = new Set(subcategories.filter((s) => s.category_id === id).map((s) => s.id))
  return products.filter((p) => p.category_id === id || (p.subcategory_id && children.has(p.subcategory_id)))
}

/** Перший абзац як опис сторінки: без розмітки Markdown. */
export function Category({ part, subPart }) {
  const catalog = useCatalog()
  const { params, search, go } = useRoute()
  const id = idFrom(part)
  const category = catalog.data?.categories.find((c) => c.id === id)
  const subs = catalog.data ? catalog.data.subcategories.filter((s) => s.category_id === id && s.count > 0) : []
  // Субкатегорія — окрема сторінка зі своєю адресою; старе ?sub= веде туди ж.
  const legacy = !subPart && Number(params.get('sub')) || 0
  const picked = subs.find((s) => s.id === (subPart ? idFrom(subPart) : legacy)) || null
  usePageMeta(picked?.name || category?.name || 'Категорія', picked?.description || category?.description)
  useEffect(() => {
    if (!legacy || !picked || !category) return
    const rest = new URLSearchParams(search); rest.delete('sub')
    const qs = rest.toString()
    go(subcategoryPath(category, picked) + (qs ? '?' + qs : ''), { replace: true, scroll: false })
  }, [legacy, picked, category, search, go])
  if (catalog.error) return <ErrorState error={catalog.error} onRetry={catalog.reload} />
  if (!catalog.data) return <SkeletonGrid />
  if (!category || (subPart && !picked)) return <NotFound />
  const all = inCategory(catalog.data.products, catalog.data.subcategories, id)
  const products = picked ? all.filter((p) => p.subcategory_id === picked.id) : all
  if (!pageExists(params, products.length)) return <NotFound />
  // Обрана субкатегорія з власним текстом показує його; інакше — текст категорії.
  const about = picked?.description?.trim() ? picked : category
  const base = categoryPath(category)
  return (
    <>
      <Breadcrumbs items={picked ? [{ label: 'Каталог', to: '/catalog' }, { label: category.name, to: base }, { label: picked.name }] : [{ label: 'Каталог', to: '/catalog' }, { label: category.name }]} />
      <h1>{picked ? picked.name : category.name}</h1>
      {products.length > 0 && products.every((p) => p.stock <= 0) && <p className="notice">Зараз у цьому розділі немає товарів у наявності. Відкрийте товар і залиште запит — повідомимо про надходження.</p>}
      <Listing products={products} subcategories={subs} activeSub={picked?.id || 0} subHref={(s) => (s ? subcategoryPath(category, s) : base)} paged />
      {/* Текст групи — лише на першій сторінці, щоб ?page=2 не повторювала його для пошуку. */}
      {pageOf(params) === 1 && <ReadMore key={about === category ? 'c' : 's' + about.id} title={about.name} text={about.description} />}
    </>
  )
}

const SORTS = [['', 'За замовчуванням'], ['price-asc', 'Спершу дешевші'], ['price-desc', 'Спершу дорожчі'], ['name', 'За назвою'], ['new', 'Спершу новинки']]

/** Підкатегорії, фільтри й сортування. Стан — в адресі: посиланням можна поділитися. */
// Скільки карток показувати за раз: ділиться на 4, 3 і 2 колонки сітки. 160+ карток одразу —
// ~3000 вузлів DOM і повільний рендер на слабких телефонах; решта — кнопкою «Показати ще».
export const PAGE_SIZE = 24
const shownKey = (path, search) => 'vapora.shown:' + path + (search ? '?' + search : '')

/** Скільки карток розкрито для цього списку; памʼятає це в межах вкладки, щоб «назад» з товару повертав на те саме місце. */
function useShown(path, search) {
  const key = shownKey(path, search)
  const read = () => Math.max(PAGE_SIZE, Number(tabStorage.get(key)) || 0)
  const [state, setState] = useState(() => ({ key, shown: read() }))
  const shown = state.key === key ? state.shown : read()
  const more = () => {
    const next = shown + PAGE_SIZE
    tabStorage.set(key, String(next))
    setState({ key, shown: next })
  }
  return [shown, more]
}

/** Сторінка списку з адреси (?page=N); 0 — такого номера не буває. Ті самі правила, що в seo.py. */
export function pageOf(params) {
  const raw = params.get('page')
  return !raw ? 1 : /^[1-9]\d{0,4}$/.test(raw) ? Number(raw) : 0
}
const pageCount = (total) => Math.max(1, Math.ceil(total / PAGE_SIZE))
const pageExists = (params, total) => pageOf(params) >= 1 && pageOf(params) <= pageCount(total)

/** Номери сторінок: до 12 — усі, інакше краї та сусіди поточної (page_window у seo.py). */
export function pageWindow(page, pages) {
  if (pages <= 12) return Array.from({ length: pages }, (_, i) => i + 1)
  const near = Array.from({ length: 5 }, (_, i) => page - 2 + i).filter((n) => n >= 1 && n <= pages)
  return [...new Set([1, 2, ...near, pages - 1, pages])].sort((a, b) => a - b)
}

/** Справжні посилання на сторінки: працюють без JavaScript і видимі пошуковикам. */
function Pagination({ page, pages, href }) {
  if (pages < 2) return null
  const numbers = pageWindow(page, pages)
  return (
    <nav className="chips pagination" aria-label="Сторінки списку">
      {numbers.map((n, i) => (
        <Fragment key={n}>
          {i > 0 && n - numbers[i - 1] > 1 && <span className="muted" aria-hidden="true">…</span>}
          <Link className="chip" to={href(n)} aria-current={n === page ? 'page' : undefined} aria-label={`Сторінка ${n}`}>{n}</Link>
        </Fragment>
      ))}
    </nav>
  )
}

/** Параметри адреси без номера сторінки: інший фільтр чи розділ — список спочатку. */
function withoutPage(search) {
  const next = new URLSearchParams(search)
  next.delete('page')
  const qs = next.toString()
  return qs ? '?' + qs : ''
}

export function Listing({ title, products, subcategories, query = '', activeSub = 0, subHref = null, paged = false }) {
  const { params, path, search, go } = useRoute()
  const sub = subHref ? 0 : Number(params.get('sub')) || 0
  const sort = params.get('sort') || ''
  const min = params.get('min') || '', max = params.get('max') || ''
  const stock = params.get('stock') === '1', fresh = params.get('new') === '1', sale = params.get('sale') === '1'
  const [draft, setDraft] = useState({ min, max })
  function update(changes) {
    const next = new URLSearchParams(params)
    next.delete('page')
    Object.entries(changes).forEach(([k, v]) => (v ? next.set(k, v) : next.delete(k)))
    const qs = next.toString()
    go(path + (qs ? '?' + qs : ''), { replace: true, scroll: false })
  }
  const list = useMemo(() => {
    let out = products
    if (sub) out = out.filter((p) => p.subcategory_id === sub)
    if (min) out = out.filter((p) => Number(p.price) >= Number(min))
    if (max) out = out.filter((p) => Number(p.price) <= Number(max))
    if (stock) out = out.filter((p) => p.stock > 0)
    if (fresh) out = out.filter((p) => p.is_new)
    if (sale) out = out.filter((p) => p.is_sale)
    const sorted = [...out]
    if (sort === 'price-asc') sorted.sort((a, b) => a.price - b.price)
    if (sort === 'price-desc') sorted.sort((a, b) => b.price - a.price)
    if (sort === 'name') sorted.sort((a, b) => a.name.localeCompare(b.name, 'uk'))
    if (sort === 'new') sorted.sort((a, b) => b.is_new - a.is_new)
    // Наявні позиції завжди вище: «немає в наявності» не має займати перший екран.
    return sorted.sort((a, b) => (b.stock > 0) - (a.stock > 0))
  }, [products, sub, min, max, stock, fresh, sale, sort])
  const active = Boolean(sub || min || max || stock || fresh || sale)
  const [shown, showMore] = useShown(path, search)
  // Фільтри в браузері можуть скоротити список — тоді остання з наявних сторінок.
  const pages = pageCount(list.length)
  const page = paged ? Math.min(Math.max(1, pageOf(params)), pages) : 1
  const start = (page - 1) * PAGE_SIZE
  const visible = list.slice(start, start + shown)
  const rest = list.length - start - visible.length
  const pageHref = (n) => {
    const next = new URLSearchParams(withoutPage(search))
    if (n > 1) next.set('page', String(n))
    const qs = next.toString()
    return path + (qs ? '?' + qs : '')
  }
  const reset = () => { setDraft({ min: '', max: '' }); update({ sub: '', min: '', max: '', stock: '', new: '', sale: '' }) }
  const filters = (
    <form className="filters-body" onSubmit={(e) => { e.preventDefault(); update({ min: draft.min, max: draft.max }) }}>
      <fieldset>
        <legend>Діапазон ціни, грн</legend>
        <div className="range">
          <label><span className="sr-only">Від</span><input inputMode="numeric" placeholder="від" value={draft.min} onChange={(e) => setDraft({ ...draft, min: e.target.value.replace(/\D/g, '') })} /></label>
          <span aria-hidden="true">—</span>
          <label><span className="sr-only">До</span><input inputMode="numeric" placeholder="до" value={draft.max} onChange={(e) => setDraft({ ...draft, max: e.target.value.replace(/\D/g, '') })} /></label>
          <button className="btn small" type="submit">OK</button>
        </div>
      </fieldset>
      <fieldset>
        <legend>Наявність і мітки</legend>
        <label className="check"><input type="checkbox" checked={stock} onChange={(e) => update({ stock: e.target.checked ? '1' : '' })} /> Лише в наявності</label>
        <label className="check"><input type="checkbox" checked={fresh} onChange={(e) => update({ new: e.target.checked ? '1' : '' })} /> Новинки</label>
        <label className="check"><input type="checkbox" checked={sale} onChange={(e) => update({ sale: e.target.checked ? '1' : '' })} /> Акції</label>
      </fieldset>
      <button type="button" className="btn block" onClick={reset} disabled={!active}>Скинути</button>
    </form>
  )
  return (
    <section className="listing" aria-label={title || 'Товари'}>
      {/* Заголовки карток — h3: без h2 над ними (категорія, пошук) порядок заголовків рветься
          для читачів екрана. Видимий заголовок там зайвий — його дає h1 сторінки. */}
      {title ? <h2>{title}</h2> : <h2 className="sr-only">Товари</h2>}
      {subcategories.length > 0 && (
        <div className="chips" role="group" aria-label="Підкатегорії">
          {subHref ? <>
            {/* Справжні посилання: пошуковик переходить на сторінки субкатегорій, фільтри зберігаються. */}
            <Link className="chip" to={subHref(null) + withoutPage(search)} aria-current={!activeSub ? 'page' : undefined}>Усі</Link>
            {subcategories.map((s) => <Link key={s.id} className="chip" to={subHref(s) + withoutPage(search)} aria-current={activeSub === s.id ? 'page' : undefined}>{s.name} <span className="muted">{s.count}</span></Link>)}
          </> : <>
            <button type="button" className="chip" aria-pressed={!sub} onClick={() => update({ sub: '' })}>Усі</button>
            {subcategories.map((s) => <button type="button" key={s.id} className="chip" aria-pressed={sub === s.id} onClick={() => update({ sub: String(s.id) })}>{s.name} <span className="muted">{s.count}</span></button>)}
          </>}
        </div>
      )}
      <div className="listing-layout">
        <aside className="card filters" aria-label="Фільтри">
          <details open={typeof window !== 'undefined' && window.matchMedia?.('(min-width: 900px)').matches}>
            <summary><Icon name="filter" size={18} /> Фільтри{active && <span className="count">•</span>}</summary>
            {filters}
          </details>
        </aside>
        <div>
          <div className="results-bar">
            <p role="status">{list.length} {plural(list.length, 'позиція', 'позиції', 'позицій')}{query && <> за запитом «{query}»</>}</p>
            <label className="sort">Сортування <select value={sort} onChange={(e) => update({ sort: e.target.value })}>{SORTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</select></label>
          </div>
          {list.length ? <>
            <ProductGrid products={visible} priority={4} />
            {rest > 0 && (
              <div className="load-more">
                <p className="muted">Показано {start ? `${start + 1}–${start + visible.length}` : visible.length} з {list.length}</p>
                <button type="button" className="btn" onClick={showMore}>Показати ще {Math.min(rest, PAGE_SIZE)}</button>
              </div>
            )}
            {paged && <Pagination page={page} pages={pages} href={pageHref} />}
          </> : (
            <Empty icon="search" title="Нічого не знайдено" text={active ? 'Спробуйте змінити або скинути фільтри.' : 'У цьому розділі поки немає позицій.'}
              action={active ? <button className="btn" onClick={reset}>Скинути фільтри</button> : <Link className="btn" to="/catalog">До каталогу</Link>} />
          )}
        </div>
      </div>
    </section>
  )
}

// ------------------------------------------------------------------ пошук

export function Search() {
  const { params, go } = useRoute()
  const q = params.get('q') || ''
  const catalog = useCatalog()
  const history = useStore(historyStore)
  const [draft, setDraft] = useState(q)
  usePageMeta(q ? `Пошук: ${q}` : 'Пошук')
  const results = catalog.data && q.trim() ? searchProducts(catalog.data.products, q) : []
  function submit(event) { event.preventDefault(); rememberSearch(draft); go(`/search?q=${encodeURIComponent(draft.trim())}`, { scroll: false }) }
  return (
    <>
      <Breadcrumbs items={[{ label: 'Пошук' }]} />
      <h1>Пошук</h1>
      <form className="search-page" role="search" aria-label="Пошук товарів" onSubmit={submit}>
        <label htmlFor="search-page-q" className="sr-only">Назва, категорія або артикул</label>
        <input id="search-page-q" type="search" value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Назва, категорія або артикул" autoFocus={!q} />
        <button className="btn primary" type="submit">Знайти</button>
      </form>
      {history.length > 0 && (
        <div className="chips" aria-label="Історія пошуку">
          {history.map((term) => <Link key={term} className="chip" to={`/search?q=${encodeURIComponent(term)}`}>{term}</Link>)}
          <button type="button" className="chip ghost" onClick={() => historyStore.set([])}>Очистити історію</button>
        </div>
      )}
      {!q.trim() ? <Empty icon="search" title="Що шукаємо?" text="Введіть назву, категорію або артикул товару." />
        : catalog.error ? <ErrorState error={catalog.error} onRetry={catalog.reload} />
        : !catalog.data ? <SkeletonGrid />
        : results.length ? <Listing products={results} subcategories={[]} query={q} />
        : <Empty icon="search" title="Нічого не знайдено" text={`За запитом «${q}» позицій немає. Перевірте написання або перегляньте каталог.`} action={<Link className="btn" to="/catalog">До каталогу</Link>} />}
    </>
  )
}

// ------------------------------------------------------------------ товар

export function Product({ part }) {
  const { params } = useRoute()
  const id = idFrom(part)
  const item = useLoad(() => api(`/api/public/products/${id}`), [id])
  const catalog = useCatalog()
  const config = useConfig()
  const favorites = useStore(favoritesStore)
  const [qty, setQty] = useState(1)
  const buyButton = useRef(null)
  const p = item.data
  const reviews = useReviews(id)
  const together = useLoad(() => api(`/api/public/related?ids=${id}`), [id])
  usePageMeta(p?.name || 'Товар', p?.description)
  useEffect(() => { if (p) track('view_item') }, [p?.id])
  if (item.error?.status === 404 || item.error?.status === 422) return <NotFound />
  if (item.error) return <ErrorState error={item.error} onRetry={item.reload} />
  // Заглушка повторює розмітку готової сторінки (крихти + фото + блок покупки), щоб після
  // завантаження нічого не зсувалося (CLS).
  if (!p) return <>
    <Breadcrumbs items={[{ label: 'Каталог', to: '/catalog' }, { label: 'Завантаження…' }]} />
    <div className="product-page"><div className="photo big sk" /><div className="card buy skeleton"><div className="sk line" /><div className="sk line short" /></div></div>
  </>
  const stock = availability(p)
  const liked = favorites.includes(p.id)
  const category = catalog.data?.categories.find((c) => c.id === p.category_id)
  // Субкатегорія в крихтах — посилання на сторінку бренду, як і в JSON-LD сервера.
  const sub = category && catalog.data?.subcategories.find((s) => s.id === p.subcategory_id && s.category_id === category.id && s.count > 0)
  const togetherIds = together.data?.together || []
  const related = similarProducts(catalog.data?.products || [], p, togetherIds)
  const delivery = config.data?.delivery
  // Товару немає — схожі наявні одразу під блоком покупки; заглушка тримає місце, поки вантажиться каталог.
  const similar = related.length > 0 ? <section aria-labelledby="related"><h2 id="related">Схожі позиції</h2><ProductGrid products={related} aside /></section>
    : p.stock <= 0 && !catalog.data && !catalog.error ? <section aria-hidden="true"><h2>Схожі позиції</h2><SkeletonGrid count={4} /></section> : null
  return (
    <>
      <Breadcrumbs items={[{ label: 'Каталог', to: '/catalog' }, ...(category ? [{ label: category.name, to: categoryPath(category) }] : []), ...(sub ? [{ label: sub.name, to: subcategoryPath(category, sub) }] : []), { label: p.name }]} />
      <div className="product-page">
        <Photo src={p.photo} alt={p.image_alt || p.name} label="Основне фото" className="big" width={p.photo_width} height={p.photo_height} />
        <section className="card buy" aria-labelledby="product-title">
          <span className="meta">{[p.category_name, p.subcategory_name, `Артикул ${p.sku}`].filter(Boolean).join(' · ')}</span>
          <h1 id="product-title">{p.name}</h1>
          <RatingLine summary={reviews.data} />
          <span className={`stock ${stock.tone}`}>{stock.label}</span>
          <p className="price big">{uah(p.price)}{p.old_price && <s>{uah(p.old_price)}</s>}</p>
          {p.stock > 0 ? (
            <div className="buy-row">
              <div className="qty" role="group" aria-label="Кількість">
                <button type="button" onClick={() => setQty(Math.max(1, qty - 1))} disabled={qty <= 1} aria-label="Зменшити кількість"><Icon name="minus" size={16} /></button>
                <output aria-live="polite">{qty}</output>
                <button type="button" onClick={() => setQty(Math.min(p.stock, qty + 1))} disabled={qty >= p.stock} aria-label="Збільшити кількість"><Icon name="plus" size={16} /></button>
              </div>
              <button ref={buyButton} className="btn primary grow" onClick={(event) => addAndShow(p, qty, event.currentTarget)}>Додати в кошик</button>
            </div>
          ) : <StockAlert product={p} autoOpen={params.get('notify') === '1'} />}
          <button className={`btn block ${liked ? 'on' : ''}`} aria-pressed={liked} onClick={() => toggleFavorite(p.id)}><Icon name="heart" filled={liked} size={18} /> {liked ? 'В обраному' : 'Додати в обране'}</button>
          <p className="fine">Продаж лише особам від {config.data?.min_age || 18} років. Вік перевіряється під час отримання.</p>
        </section>
      </div>
      {p.stock <= 0 && similar}
      <section aria-labelledby="specs"><h2 id="specs">Характеристики</h2>
        <dl className="card specs">
          {(p.specs || []).map((row) => <div key={row.name}><dt>{row.name}</dt><dd>{row.value}</dd></div>)}
          <div><dt>Категорія</dt><dd>{p.category_name || '—'}</dd></div>
          {p.subcategory_name && <div><dt>Підкатегорія</dt><dd>{p.subcategory_name}</dd></div>}
          <div><dt>Артикул</dt><dd>{p.sku}</dd></div>
          <div><dt>Наявність</dt><dd>{stock.label}</dd></div>
        </dl>
      </section>
      <section aria-labelledby="docs"><h2 id="docs">Опис та умови</h2>
        <div className="card accordion">
          <details open><summary>Опис</summary>{p.description ? <Text breaks>{p.description}</Text> : <p className="muted">Опис готується.</p>}</details>
          <details><summary>Доставка</summary><p>Нова пошта: {delivery ? `${delivery.days}, від ${delivery.cost_from} грн за тарифами перевізника.` : 'за тарифами перевізника.'} <Link to="/delivery">Докладніше</Link></p></details>
          <details><summary>Оплата</summary><p>Накладений платіж або переказ на картку після підтвердження. <Link to="/payment">Докладніше</Link></p></details>
          <details><summary>Гарантія та повернення</summary><p>Згідно із Законом «Про захист прав споживачів». <Link to="/returns">Умови повернення</Link></p></details>
        </div>
      </section>
      <Suspense fallback={null}>{p.companions && <Companions data={p.companions} />}</Suspense>
      <Suspense fallback={null}>{together.data && <AlsoBought ids={[p.id]} data={together.data} exclude={p.companions?.products} />}</Suspense>
      {p.stock > 0 && similar}
      <Suspense fallback={null}><Reviews reviews={reviews} /></Suspense>
      {p.stock > 0 && <StickyBuy product={p} qty={qty} target={buyButton} />}
    </>
  )
}

/** Телефон: коли основна кнопка «Додати в кошик» пішла за верхній край екрана, над нижньою
 *  навігацією виїжджає панель «назва · ціна · У кошик» (та сама кількість). Поки основна кнопка
 *  видна або ще нижче, панелі немає: дві однакові кнопки на екрані плутають. На ПК блок покупки
 *  й так поруч із фото, тому панель лише для ≤ 900 px (styles.css). */
function StickyBuy({ product, qty, target }) {
  const [shown, setShown] = useState(false)
  useEffect(() => {
    // Прокрутка, а не IntersectionObserver: різкий жест перекидає кнопку з-під нижнього краю
    // одразу за верхній, обидва стани «не видно», і спостерігач мовчить. Перевірка — раз на кадр.
    let frame = 0
    const check = () => {
      frame = 0
      const el = target.current
      // Кнопка під липкою шапкою вже не видна: межа — нижній край шапки.
      const header = document.querySelector('.site-header')?.getBoundingClientRect().bottom || 0
      setShown(Boolean(el) && el.getBoundingClientRect().bottom < header)
    }
    const schedule = () => { if (!frame) frame = requestAnimationFrame(check) }
    check()
    window.addEventListener('scroll', schedule, { passive: true })
    window.addEventListener('resize', schedule)
    return () => { window.removeEventListener('scroll', schedule); window.removeEventListener('resize', schedule); cancelAnimationFrame(frame) }
  }, [target, product.id])
  return (
    <div className={`sticky-buy${shown ? ' shown' : ''}`} inert={shown ? undefined : ''} aria-hidden={!shown}>
      <div className="sticky-buy-text">
        <span className="sticky-buy-name">{product.name}</span>
        <span className="price">{uah(product.price)}{product.old_price && <s>{uah(product.old_price)}</s>}</span>
      </div>
      <button className="btn primary" onClick={(event) => addAndShow(product, qty, event.currentTarget)}>У кошик{qty > 1 ? ` · ${qty}` : ''}</button>
    </div>
  )
}

// ------------------------------------------------------------------ обране

export function Favorites() {
  const favorites = useStore(favoritesStore)
  const catalog = useCatalog()
  usePageMeta('Обране')
  const items = (catalog.data?.products || []).filter((p) => favorites.includes(p.id))
  const missing = catalog.data ? favorites.length - items.length : 0
  return (
    <>
      <Breadcrumbs items={[{ label: 'Обране' }]} />
      <h1>Обране</h1>
      {catalog.error ? <ErrorState error={catalog.error} onRetry={catalog.reload} /> : !catalog.data ? <SkeletonGrid count={4} />
        : items.length ? <ProductGrid products={items} />
        : <Empty icon="heart" title="Список обраного порожній" text="Натискайте на сердечко в картці товару, щоб зберегти позицію тут." action={<Link className="btn" to="/catalog">До каталогу</Link>} />}
      {missing > 0 && <p className="notice">{missing} {plural(missing, 'позиція більше не продається', 'позиції більше не продаються', 'позицій більше не продаються')} і прихована зі списку.</p>}
    </>
  )
}
