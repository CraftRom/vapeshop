// Спільний стенд DOM-тестів: зібраний одним файлом бандл dist-test/ (див. vite.config.js) у jsdom з підміною fetch.
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { JSDOM } from 'jsdom'

const assets = new URL('../dist-test/assets/', import.meta.url)
export const bundle = readFileSync(new URL(readdirSync(assets).find((n) => /^index-.*\.js$/.test(n)), assets), 'utf8')

export const CSRF = 'c'.repeat(48)
export const catalog = {
  categories: [
    { id: 1, name: 'Рідини', description: '', count: 2 },
    { id: 2, name: 'Пристрої', description: '', count: 1 },
  ],
  subcategories: [{ id: 11, name: 'Сольові', category_id: 1, count: 1 }],
  truncated: false,
  products: [
    { id: 7, name: 'Рідина Ягоди 30 мл', sku: 'L-7', category_id: 1, category_name: 'Рідини', subcategory_id: 11, subcategory_name: 'Сольові', price: '320.00', old_price: null, stock: 5, is_new: true, is_sale: false, photo: null, description: 'Короткий опис' },
    { id: 8, name: 'Рідина Мʼята 30 мл', sku: 'L-8', category_id: 1, category_name: 'Рідини', subcategory_id: null, subcategory_name: null, price: '280.00', old_price: '300.00', stock: 0, is_new: false, is_sale: true, photo: null, description: '' },
    { id: 9, name: 'Под-система Лайт', sku: 'D-9', category_id: 2, category_name: 'Пристрої', subcategory_id: null, subcategory_name: null, price: '900.00', old_price: null, stock: 2, is_new: false, is_sale: false, photo: null, description: '' },
  ],
}
export const config = {
  shop_name: 'Vaporka', currency: 'UAH', min_age: 18, age_gate: true, hero_title: 'Каталог Vaporka', hero_text: 'Опис магазину',
  contacts: { phone: '+380 44 000 00 00', email: 'shop@example.com', hours: 'Пн–Пт 10–19', bot: 'https://t.me/example_bot' },
  delivery: { cost_from: '70', days: '1–3 дні', cod_percent: '2', cod_fixed: '20', courier_enabled: false, novaposhta_enabled: false },
  faq: ['Статус', 'Доставка', 'Скасування', 'Вік'].map((q) => ({ q, a: 'Відповідь: ' + q })),
  google_client_id: '', legal_ready: true,
}
export const response = (data, status = 200) => new Response(JSON.stringify(data), { status, headers: { 'content-type': 'application/json' } })

export async function waitFor(check, message = 'DOM did not become ready') {
  const until = Date.now() + 4000
  while (Date.now() < until) { if (check()) return; await new Promise((r) => setTimeout(r, 15)) }
  assert.ok(check(), message)
}

export function type(window, element, value) {
  const proto = element.tagName === 'TEXTAREA' ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype
  Object.getOwnPropertyDescriptor(proto, 'value').set.call(element, value)
  element.dispatchEvent(new window.Event('input', { bubbles: true }))
}

export const byText = (document, selector, text) => [...document.querySelectorAll(selector)].find((e) => e.textContent.trim().includes(text))

/** Монтує сайт за адресою path. routes(url, method, body) може повернути Response — інакше стандартні відповіді. */
export function mount({ path = '/', storage = {}, routes = () => null, ageConfirmed = true, setup = null } = {}) {
  const dom = new JSDOM('<!doctype html><html><head><title>Vaporka</title><meta name="description" content="x"></head><body><div id="root"></div></body></html>',
    { url: 'https://vapora.example' + path, runScripts: 'outside-only', pretendToBeVisual: true })
  const { window } = dom
  const calls = []
  window.scrollTo = () => {}
  window.confirm = () => true
  if (ageConfirmed) window.localStorage.setItem('vapora.age-confirmed', 'true')
  for (const [k, v] of Object.entries(storage)) window.localStorage.setItem(k, JSON.stringify(v))
  window.fetch = async (input, options = {}) => {
    const url = new URL(input, window.location.href), method = options.method || 'GET'
    const body = options.body ? JSON.parse(options.body) : null
    calls.push({ url, method, body, headers: options.headers || {} })
    const custom = await routes(url, method, body)
    if (custom) return custom
    if (url.pathname === '/api/web/session') return response({ account: { signed_in: false, has_session: false }, csrf: CSRF })
    if (url.pathname === '/api/public/site-config') return response(config)
    if (url.pathname === '/api/public/catalog') return response(catalog)
    if (url.pathname === '/api/public/blog') return response({ items: [], total: 0, rubrics: [] })
    const product = url.pathname.match(/^\/api\/public\/products\/(\d+)$/)
    if (product) { const p = catalog.products.find((x) => x.id === Number(product[1])); return p ? response(p) : response({ detail: 'Товар не знайдено' }, 404) }
    return response({ detail: 'not found' }, 404)
  }
  setup?.(window)  // підміна браузерних API (анімації, matchMedia) до старту сайту
  window.eval(bundle)
  return { window, document: window.document, calls, close: () => window.close() }
}
