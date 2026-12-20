// Швидкість і стабільність сайту-вітрини (продакшн-збірка website/dist) на слабкому телефоні:
// CLS, LCP, обсяг JS першого екрана, кількість карток у DOM і axe без серйозних порушень.
// API підмінено нейтральними даними з затримкою, як у мобільній мережі.
import { chromium, devices } from 'playwright'
import { existsSync, mkdirSync, readFileSync } from 'node:fs'
import { extname, join } from 'node:path'
import { createRequire } from 'node:module'

const ROOT = new URL('../website/dist/', import.meta.url).pathname
const AXE = readFileSync(createRequire(import.meta.url).resolve('axe-core/axe.min.js'), 'utf8')
const output = process.env.QA_OUTPUT_DIR || new URL('./output/', import.meta.url).pathname
mkdirSync(output, { recursive: true })
if (!existsSync(join(ROOT, 'index.html'))) { console.error('website/dist is missing: run npm run build --prefix website'); process.exit(1) }

// Бюджети (мобільний, CPU ×4). LCP локально без мережі — межа з запасом до 2,5 с Google.
const BUDGET = { cls: 0.05, lcp: 2500, firstJsKb: 230, cards: 24 }
const API_DELAY = 300
const ORIGIN = 'https://shop.test'

const photo = (hue) => 'data:image/svg+xml,' + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" width="600" height="600"><rect width="600" height="600" fill="hsl(${hue} 40% 70%)"/></svg>`)
const products = Array.from({ length: 60 }, (_, i) => ({
  id: i + 1, name: `Позиція ${i + 1} з довгою назвою для перевірки перенесення`, sku: `QA-${i + 1}`,
  category_id: i < 30 ? 1 : 2 + (i % 3), category_name: '', subcategory_id: null, subcategory_name: null,
  price: String(200 + i * 10), old_price: i % 7 === 0 ? String(300 + i * 10) : null, stock: i % 9 === 0 ? 0 : 5,
  is_new: i % 5 === 0, is_sale: i % 7 === 0, photo: photo(i * 6), description: 'Короткий опис позиції.',
}))
const catalog = {
  // Як на живому сайті: 4 категорії з товарами (+1 порожня, яку головна не показує).
  categories: [['Рідини', 'ridyny'], ['Пристрої', 'prystroi'], ['Одноразки', 'odnorazky'], ['Картриджі', 'kartrydzhi'], ['Аксесуари', 'aksesuary']]
    .map(([name, slug], i) => ({ id: i + 1, name, slug, description: '', count: products.filter((p) => p.category_id === i + 1).length })),
  subcategories: [], products, truncated: false,
}
const config = {
  shop_name: 'Магазин', currency: 'UAH', min_age: 18, age_gate: true, hero_title: 'Каталог', hero_text: 'Опис',
  contacts: { phone: '+380 44 000 00 00', email: 'shop@example.com', hours: 'Пн–Пт 10–19', bot: '' },
  delivery: { cost_from: '70', days: '1–3 дні', cod_percent: '2', cod_fixed: '20', courier_enabled: false, novaposhta_enabled: false },
  google_client_id: '', legal_ready: true, blog_enabled: false,
}
function api(path) {
  if (path === '/api/web/session') return { account: { signed_in: false, has_session: false }, csrf: 'c'.repeat(48) }
  if (path === '/api/public/site-config') return config
  if (path === '/api/public/catalog') return catalog
  if (path === '/api/public/related') return { together: [5, 7, 8] }
  if (/^\/api\/public\/products\/\d+\/reviews$/.test(path)) return {
    count: 3, average: 4.7, distribution: { 5: 2, 4: 1, 3: 0, 2: 0, 1: 0 }, has_more: false,
    items: [5, 5, 4].map((rating, i) => ({ id: i + 1, rating, author: 'Покупець ' + (i + 1), created_at: '2026-12-01T10:00:00Z', verified: true,
      text: i === 2 ? '' : 'Смак яскравий, вистачає надовго, рекомендую. '.repeat(i + 1), reply: i === 0 ? 'Дякуємо за відгук!' : '' })),
  }
  const product = path.match(/^\/api\/public\/products\/(\d+)$/)
  if (product) return { ...products[Number(product[1]) - 1], description: 'Опис товару.\n\n## Склад\n\n- пункт\n- пункт' }
  return null
}
// Як nginx SSI /__seo_body (shop/services/seo.py body_for): HTML сторінки до JavaScript у #root.
const link = (p) => `<li><a href="/product/${p.id}-x">${p.name}</a> — ${p.price} грн</li>`
function prerender(path) {
  const crumbs = (last) => `<nav class="crumbs" aria-label="Навігація"><a href="/">Головна</a> / <a href="/catalog">Каталог</a> / ${last}</nav>`
  const list = (items) => `<ul class="prerender-list">${items.map(link).join('')}</ul>`
  if (path === '/catalog') return `<main class="wrap prerender">${crumbs('Каталог')}<h1>Каталог</h1>${list(products)}</main>`
  if (path === '/catalog/1-ridyny') return `<main class="wrap prerender">${crumbs('Рідини')}<h1>Рідини</h1>${list(products.filter((p) => p.category_id === 1))}</main>`
  const match = path.match(/^\/product\/(\d+)/)
  if (match) { const p = products[Number(match[1]) - 1]; return `<main class="wrap prerender">${crumbs(p.name)}<h1>${p.name}</h1><p>Опис товару.</p><p><strong>${p.price} грн</strong> · Є в наявності · Артикул ${p.sku}</p></main>` }
  return ''
}
const TYPES = { '.js': 'text/javascript', '.css': 'text/css', '.html': 'text/html', '.svg': 'image/svg+xml', '.png': 'image/png', '.json': 'application/json' }

const pages = [['/', 'головна'], ['/catalog', 'каталог'], ['/catalog/1-ridyny', 'категорія'], ['/product/3-pozytsiia-3', 'товар'], ['/cart', 'кошик']]
const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH, args: ['--no-sandbox', '--disable-dev-shm-usage'] } : {}) })
let checks = 0
const failures = []
const check = (ok, label) => { checks++; console.log(`${ok ? 'PASS' : 'FAIL'} ${label}`); if (!ok) failures.push(label) }
try {
  for (const [path, name] of pages) {
    const context = await browser.newContext({ ...devices['Moto G4'], bypassCSP: true })
    const page = await context.newPage()
    const cdp = await context.newCDPSession(page)
    await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 })
    const errors = [], scripts = new Map()
    page.on('pageerror', (error) => errors.push(error.message))
    await context.addInitScript(() => {
      localStorage.setItem('vapora.age-confirmed', 'true')
      window.__cls = 0; window.__lcp = 0; window.__shifts = []
      const describe = (n) => !n ? '?' : n.nodeType === 1 ? n.tagName.toLowerCase() + (n.className && typeof n.className === 'string' ? '.' + n.className.trim().split(/\s+/).join('.') : '') : '#text'
      new PerformanceObserver((list) => { for (const e of list.getEntries()) if (!e.hadRecentInput) {
        window.__cls += e.value
        window.__shifts.push(`${e.value.toFixed(3)}@${Math.round(e.startTime)}: ` + e.sources.map((x) => `${describe(x.node)} y${Math.round(x.previousRect.y)}→${Math.round(x.currentRect.y)} h${Math.round(x.previousRect.height)}→${Math.round(x.currentRect.height)}`).join(', '))
      } }).observe({ type: 'layout-shift', buffered: true })
      new PerformanceObserver((list) => { for (const e of list.getEntries()) window.__lcp = e.startTime }).observe({ type: 'largest-contentful-paint', buffered: true })
    })
    await context.route(ORIGIN + '/**', async (route) => {
      const url = new URL(route.request().url())
      if (url.pathname.startsWith('/api/')) {
        const data = api(url.pathname)
        await new Promise((resolve) => setTimeout(resolve, API_DELAY))
        return route.fulfill({ status: data ? 200 : 404, contentType: 'application/json', body: JSON.stringify(data || { detail: 'not found' }) })
      }
      const file = join(ROOT, url.pathname.startsWith('/assets/') || extname(url.pathname) ? url.pathname : 'index.html')
      if (!existsSync(file)) return route.fulfill({ status: 404, body: '' })
      let body = readFileSync(file)
      if (file.endsWith('index.html')) body = body.toString().replace('<!--# include virtual="/__seo_body" -->', prerender(url.pathname))
      if (file.endsWith('.js')) scripts.set(url.pathname, body.length)
      return route.fulfill({ status: 200, contentType: TYPES[extname(file)] || 'application/octet-stream', body })
    })
    await page.goto(ORIGIN + path, { waitUntil: 'networkidle' })
    await page.waitForTimeout(1200)
    const { cls, lcp, cards, shifts } = await page.evaluate(() => ({ cls: window.__cls, lcp: window.__lcp, shifts: window.__shifts, cards: document.querySelectorAll('article.product').length }))
    check(errors.length === 0, `${name}: без помилок JS ${errors.join('; ')}`)
    check(cls <= BUDGET.cls, `${name}: CLS ${cls.toFixed(3)} ≤ ${BUDGET.cls}` + (cls > BUDGET.cls ? '\n    ' + shifts.join('\n    ') : ''))
    check(lcp > 0 && lcp <= BUDGET.lcp, `${name}: LCP ${Math.round(lcp)} мс ≤ ${BUDGET.lcp}`)
    check(cards <= BUDGET.cards + 8, `${name}: карток у DOM ${cards} (порціями по ${BUDGET.cards})`)
    if (path === '/') {
      // Перший екран головної: лише стартові шматки, без кошика й кабінету (ті приходять пізніше, у вільний час).
      const first = await page.evaluate(() => performance.getEntriesByType('resource').filter((e) => e.initiatorType === 'script' || e.name.endsWith('.js')).filter((e) => e.startTime < (window.__lcp || 1e9)).map((e) => new URL(e.name).pathname))
      const kb = first.reduce((sum, p) => sum + (scripts.get(p) || 0), 0) / 1024
      check(kb <= BUDGET.firstJsKb, `${name}: JS до LCP ${kb.toFixed(0)} кБ (без стиснення) ≤ ${BUDGET.firstJsKb}`)
      check(!first.some((p) => /\/(cart|account|content|react-markdown)-/.test(p)), `${name}: кошик/кабінет/markdown не блокують перший екран`)
    }
    await page.addScriptTag({ content: AXE })
    const violations = await page.evaluate(async () => (await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] } }))
      .violations.filter((v) => ['serious', 'critical'].includes(v.impact)).map((v) => `${v.id} (${v.nodes[0]?.target.join(' ')})`))
    check(violations.length === 0, `${name}: axe без серйозних порушень ${violations.join(', ')}`)
    if (path === '/catalog/1-ridyny') {
      await page.getByRole('button', { name: /Показати ще/ }).click()
      await page.waitForFunction(() => document.querySelectorAll('section.listing article.product').length > 24)
      check(true, `${name}: «Показати ще» додає картки`)
    }
    await page.screenshot({ path: join(output, `website-vitals-${name}.png`) })
    await context.close()
  }
} finally {
  await browser.close()
}
console.log(`website vitals: ${checks - failures.length}/${checks}`)
if (failures.length) { console.error('FAILED:\n' + failures.join('\n')); process.exit(1) }
