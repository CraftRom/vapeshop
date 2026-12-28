// Спільні тестові дані сайту-вітрини: нейтральний каталог, налаштування, відгуки
// і prerender, як його віддає shop/services/seo.py. Використовують
// browser-website-vitals.mjs і browser-website-visual.mjs.
import { existsSync, readFileSync } from 'node:fs'
import { extname, join } from 'node:path'

export const photo = (hue) => 'data:image/svg+xml,' + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="600" height="600"><rect width="600" height="600" fill="hsl(${hue} 40% 70%)"/></svg>`)
export const products = Array.from({ length: 60 }, (_, i) => ({
  id: i + 1, name: `Позиція ${i + 1} з довгою назвою для перевірки перенесення`, sku: `QA-${i + 1}`,
  category_id: i < 30 ? 1 : 2 + (i % 3), category_name: '', subcategory_id: null, subcategory_name: null,
  price: String(200 + i * 10), old_price: i % 7 === 0 ? String(300 + i * 10) : null, stock: i % 9 === 0 ? 0 : 5,
  is_new: i % 5 === 0, is_sale: i % 7 === 0, photo: photo(i * 6), description: 'Короткий опис позиції.',
}))
export const catalog = {
  // Як на живому сайті: 4 категорії з товарами (+1 порожня, яку головна не показує).
  categories: [['Рідини', 'ridyny'], ['Пристрої', 'prystroi'], ['Одноразки', 'odnorazky'], ['Картриджі', 'kartrydzhi'], ['Аксесуари', 'aksesuary']]
    .map(([name, slug], i) => ({ id: i + 1, name, slug, description: '', count: products.filter((p) => p.category_id === i + 1).length })),
  subcategories: [], products, truncated: false,
}
export const config = {
  shop_name: 'Магазин', currency: 'UAH', min_age: 18, age_gate: true, hero_title: 'Каталог', hero_text: 'Опис',
  contacts: { phone: '+380 44 000 00 00', email: 'shop@example.com', hours: 'Пн–Пт 10–19', bot: '' },
  delivery: { cost_from: '70', days: '1–3 дні', cod_percent: '2', cod_fixed: '20', courier_enabled: false, novaposhta_enabled: false },
  faq: [], google_client_id: '', legal_ready: true, blog_enabled: false,
}
export function api(path, body = null) {
  if (path === '/api/web/session') return { account: { signed_in: false, has_session: false }, csrf: 'c'.repeat(48) }
  if (path === '/api/public/site-config') return config
  if (path === '/api/public/catalog') return catalog
  if (path === '/api/public/related') return { together: [5, 7, 8] }
  if (/^\/api\/public\/products\/\d+\/reviews$/.test(path)) return {
    count: 3, average: 4.7, distribution: { 5: 2, 4: 1, 3: 0, 2: 0, 1: 0 }, has_more: false,
    items: [5, 5, 4].map((rating, i) => ({ id: i + 1, rating, author: 'Покупець ' + (i + 1), created_at: '2026-12-01T10:00:00Z', verified: true,
      text: i === 2 ? '' : 'Смак яскравий, вистачає надовго, рекомендую. '.repeat(i + 1), reply: i === 0 ? 'Дякуємо за відгук!' : '' })),
  }
  // Кошик і оформлення: ціни й залишки з того ж каталогу, без промокоду.
  const lines = (body?.items || []).map(({ product_id, qty }) => ({ p: products[product_id - 1], qty })).filter((l) => l.p)
  if (path === '/api/web/cart/check') return {
    items: lines.map(({ p }) => ({ product_id: p.id, price: p.price, stock: p.stock, available: p.stock > 0, name: p.name })), shipping_offers: [],
  }
  if (path === '/api/web/checkout/quote') {
    const items = lines.map(({ p, qty }) => ({ product_id: p.id, name: p.name, qty, price: p.price, line_total: String(Number(p.price) * qty) }))
    const subtotal = String(items.reduce((sum, l) => sum + Number(l.line_total), 0))
    return { items, subtotal, discount: '0', bonus_used: '0', total: subtotal, quote_token: 'q'.repeat(32), shipping_offers: [] }
  }
  const product = path.match(/^\/api\/public\/products\/(\d+)$/)
  if (product) return { ...products[Number(product[1]) - 1], description: 'Опис товару.\n\n## Склад\n\n- пункт\n- пункт' }
  return null
}
// Як nginx SSI /__seo_body (shop/services/seo.py body_for): HTML сторінки до JavaScript у #root.
const link = (p) => `<li><a href="/product/${p.id}-x">${p.name}</a> — ${p.price} грн</li>`
const PER_PAGE = 24
const byStock = (items) => [...items].sort((x, y) => (y.stock > 0) - (x.stock > 0))
export function prerender(path, page = 1) {
  const crumbs = (...items) => `<nav class="crumbs" aria-label="Навігаційний ланцюжок"><ol>${[['Головна', '/'], ...items.slice(0, -1)].map(([n, to]) => `<li><a href="${to}">${n}</a></li>`).join('')}<li><span aria-current="page">${items.at(-1)[0]}</span></li></ol></nav>`
  const list = (items) => `<ul class="prerender-list">${items.map(link).join('')}</ul>`
  const paged = (items) => {
    const pages = Math.ceil(items.length / PER_PAGE)
    const links = Array.from({ length: pages }, (_, i) => `<a href="${path}${i ? '?page=' + (i + 1) : ''}" class="chip"${i + 1 === page ? ' aria-current="page"' : ''} aria-label="Сторінка ${i + 1}">${i + 1}</a>`).join('')
    return list(byStock(items).slice((page - 1) * PER_PAGE, page * PER_PAGE)) + (pages > 1 ? `<nav class="chips pagination" aria-label="Сторінки списку">${links}</nav>` : '')
  }
  const wrap = (inner) => `<main class="wrap prerender" data-prerender="">${inner}<nav class="prerender-info" aria-label="Покупцям"><a href="/catalog">Каталог</a> <a href="/delivery">Доставка</a> <a href="/contacts">Контакти</a></nav><p class="fine">18+ · Продаж лише особам від 18 років. Вік перевіряється під час отримання.</p></main>`
  if (path === '/') return wrap(`<section class="card hero"><div><p class="eyebrow">${config.shop_name} · 18+</p><h1>${config.hero_title}</h1><p class="muted">${config.hero_text}</p><div class="hero-actions"><a href="/catalog" class="btn primary">Перейти до каталогу</a><a href="/delivery" class="btn">Доставка й оплата</a></div></div></section><section><h2>Асортимент</h2>${list(products.filter((p) => p.stock > 0).slice(0, 8))}</section>`)
  if (path === '/catalog') return wrap(`${crumbs(['Каталог'])}<h1>Каталог</h1>${paged(products)}`)
  if (path === '/catalog/1-ridyny') return wrap(`${crumbs(['Каталог', '/catalog'], ['Рідини'])}<h1>Рідини</h1>${paged(products.filter((p) => p.category_id === 1))}`)
  const match = path.match(/^\/product\/(\d+)/)
  if (match) {
    const p = products[Number(match[1]) - 1]
    return wrap(`${crumbs(['Каталог', '/catalog'], [p.name])}<div class="product-page"><div class="photo big"><img src="${p.photo}" alt="${p.name}" width="600" height="600" loading="eager" fetchpriority="high" decoding="async" /></div><section class="card buy"><span class="meta">Артикул ${p.sku}</span><h1>${p.name}</h1><span class="stock in">В наявності</span><p class="price big">${p.price} грн</p></section></div><section><h2>Опис</h2><div class="prose"><p>Опис товару.</p></div></section>`)
  }
  return ''
}
export const TYPES = { '.woff2': 'font/woff2', '.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png', '.json': 'application/json' }

export const ORIGIN = 'https://shop.test'
export const ROOT = new URL('../website/dist/', import.meta.url).pathname

// Роздає website/dist і підмінене API на ORIGIN, як nginx на production (SSI /__seo_body).
export async function serveSite(context, { delay = 0, scripts = null, overrides = {}, head = '', files = {} } = {}) {
  await context.route(ORIGIN + '/**', async (route) => {
    const url = new URL(route.request().url())
    if (url.pathname.startsWith('/api/')) {
      let body = null
      try { body = route.request().postDataJSON() } catch { body = null }
      const data = url.pathname in overrides ? overrides[url.pathname] : api(url.pathname, body)
      if (delay) await new Promise((resolve) => setTimeout(resolve, delay))
      return route.fulfill({ status: data ? 200 : 404, contentType: 'application/json', body: JSON.stringify(data || { detail: 'not found' }) })
    }
    if (url.pathname in files) return route.fulfill({ status: 200, contentType: TYPES[extname(url.pathname)] || 'application/octet-stream', body: readFileSync(files[url.pathname]) })
    const file = join(ROOT, url.pathname.startsWith('/assets/') || extname(url.pathname) ? url.pathname : 'index.html')
    if (!existsSync(file)) return route.fulfill({ status: 404, body: '' })
    let body = readFileSync(file)
    if (file.endsWith('index.html')) body = body.toString().replace('<!--# include virtual="/__seo_body" -->', prerender(url.pathname, Number(url.searchParams.get('page')) || 1)).replace('</head>', head + '</head>')
    if (scripts && file.endsWith('.js')) scripts.set(url.pathname, body.length)
    return route.fulfill({ status: 200, contentType: TYPES[extname(file)] || 'application/octet-stream', body })
  })
}
