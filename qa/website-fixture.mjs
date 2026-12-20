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
  google_client_id: '', legal_ready: true, blog_enabled: false,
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
export function prerender(path) {
  const crumbs = (last) => `<nav class="crumbs" aria-label="Навігація"><a href="/">Головна</a> / <a href="/catalog">Каталог</a> / ${last}</nav>`
  const list = (items) => `<ul class="prerender-list">${items.map(link).join('')}</ul>`
  if (path === '/catalog') return `<main class="wrap prerender">${crumbs('Каталог')}<h1>Каталог</h1>${list(products)}</main>`
  if (path === '/catalog/1-ridyny') return `<main class="wrap prerender">${crumbs('Рідини')}<h1>Рідини</h1>${list(products.filter((p) => p.category_id === 1))}</main>`
  const match = path.match(/^\/product\/(\d+)/)
  if (match) { const p = products[Number(match[1]) - 1]; return `<main class="wrap prerender">${crumbs(p.name)}<h1>${p.name}</h1><p>Опис товару.</p><p><strong>${p.price} грн</strong> · Є в наявності · Артикул ${p.sku}</p></main>` }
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
    if (file.endsWith('index.html')) body = body.toString().replace('<!--# include virtual="/__seo_body" -->', prerender(url.pathname)).replace('</head>', head + '</head>')
    if (scripts && file.endsWith('.js')) scripts.set(url.pathname, body.length)
    return route.fulfill({ status: 200, contentType: TYPES[extname(file)] || 'application/octet-stream', body })
  })
}
