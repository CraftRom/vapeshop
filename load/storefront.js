// Навантаження вітрини сайту: людина відкриває сторінки, каталог, товар,
// рекомендації, перевіряє кошик і шукає місто Нової пошти.
//
// Тест ЛИШЕ ЧИТАЄ. Він не оформлює замовлень, не створює гостьових
// акаунтів (/checkout/quote), не пише подій воронки (/api/public/funnel)
// і не шле помилок JS — інакше засмітив би статистику й базу.
//
// Запуск — через load/run.sh (там же захист від випадкового стрес-тесту
// production). Змінні:
//   BASE_URL   — куди бити: https://staging.vapora.pp.ua або http://api:8000
//   SITE_HOST  — заголовок Host, якщо BASE_URL — внутрішня адреса API
//   PROFILE    — smoke | load | stress | spike (див. PROFILES нижче)
//   NP         — 1, щоб шукати міста Нової пошти (за замовчуванням 1)
//   API_ONLY   — 1, щоб не відкривати HTML-сторінки (для прямого API)
import http from 'k6/http'
import { check, group, sleep } from 'k6'
import { Counter, Rate } from 'k6/metrics'

const BASE = (__ENV.BASE_URL || 'http://localhost:8000').replace(/\/$/, '')
const HOST = __ENV.SITE_HOST || ''
const PROFILE = __ENV.PROFILE || 'smoke'
const NP = (__ENV.NP || '1') === '1'
const API_ONLY = (__ENV.API_ONLY || '0') === '1'

// Покупець не клацає без пауз: 1–4 с між кроками. Тож 20 VU — це приблизно
// 20 людей на сайті одночасно, а не 20 запитів за секунду.
export const PROFILES = {
  smoke: { stages: [{ duration: '30s', target: 2 }] },
  load: { stages: [{ duration: '2m', target: 20 }, { duration: '5m', target: 20 }, { duration: '1m', target: 0 }] },
  stress: { stages: [{ duration: '2m', target: 20 }, { duration: '3m', target: 50 }, { duration: '3m', target: 100 },
                     { duration: '2m', target: 150 }, { duration: '1m', target: 0 }] },
  spike: { stages: [{ duration: '30s', target: 5 }, { duration: '20s', target: 120 }, { duration: '1m', target: 120 },
                    { duration: '20s', target: 5 }, { duration: '30s', target: 0 }] },
}

const limited = new Rate('rate_limited')
const serverErrors = new Counter('server_errors')

export const options = {
  scenarios: { shoppers: { executor: 'ramping-vus', startVUs: 0, ...PROFILES[PROFILE] } },
  // Межі — те, що покупець ще не відчуває як «гальмує». Порушення валить запуск.
  thresholds: {
    http_req_failed: ['rate<0.01'],
    rate_limited: ['rate<0.01'],
    'http_req_duration{name:site-config}': ['p(95)<400'],
    'http_req_duration{name:catalog}': ['p(95)<800'],
    'http_req_duration{name:product}': ['p(95)<500'],
    'http_req_duration{name:related}': ['p(95)<600'],
    'http_req_duration{name:cart-check}': ['p(95)<500'],
    'http_req_duration{name:np-cities}': ['p(95)<1500'],
    'http_req_duration{name:page}': ['p(95)<500'],
    http_req_duration: ['p(95)<1000'],
  },
  summaryTrendStats: ['avg', 'med', 'p(90)', 'p(95)', 'p(99)', 'max'],
  userAgent: 'Vapora-load-test/1.0 (k6)',
}

const headers = HOST ? { Host: HOST } : {}
// 429 — це nginx, а не збій застосунку: рахуємо окремо й не валимо ним http_req_failed.
http.setResponseCallback(http.expectedStatuses({ min: 200, max: 399 }, 404, 429))

function get(path, name) {
  const res = http.get(`${BASE}${path}`, { headers, tags: { name } })
  track(res)
  return res
}

function post(path, body, name) {
  const res = http.post(`${BASE}${path}`, JSON.stringify(body),
    { headers: { ...headers, 'Content-Type': 'application/json' }, tags: { name } })
  track(res)
  return res
}

function track(res) {
  limited.add(res.status === 429)
  if (res.status >= 500) serverErrors.add(1, { status: String(res.status) })
}

function pause() { sleep(1 + Math.random() * 3) }
function pick(list) { return list[Math.floor(Math.random() * list.length)] }

const CITIES = ['Київ', 'Львів', 'Одеса', 'Дніпро', 'Харків', 'Вінниця', 'Хмельницький', 'Полтава']
const PAGES = ['/', '/catalog', '/delivery', '/contacts']

export function setup() {
  const res = http.get(`${BASE}/api/public/catalog`, { headers })
  if (res.status !== 200) throw new Error(`каталог не відповів: HTTP ${res.status}`)
  const products = (res.json('products') || []).filter((p) => p && p.id).map((p) => p.id)
  if (!products.length) throw new Error('у каталозі немає товарів: навантаження не матиме сенсу')
  return { products }
}

export default function (data) {
  group('вхід на сайт', () => {
    if (!API_ONLY) check(get(pick(PAGES), 'page'), { 'сторінка 200': (r) => r.status === 200 })
    check(get('/api/public/site-config', 'site-config'), { 'site-config 200': (r) => r.status === 200 })
  })
  pause()
  group('каталог', () => {
    check(get('/api/public/catalog', 'catalog'), { 'каталог 200': (r) => r.status === 200 })
  })
  pause()
  const first = pick(data.products)
  const second = pick(data.products)
  group('товар', () => {
    check(get(`/api/public/products/${first}`, 'product'), { 'товар 200': (r) => r.status === 200 })
    check(get(`/api/public/related?ids=${first}`, 'related'), { 'рекомендації 200': (r) => r.status === 200 })
  })
  pause()
  group('кошик', () => {
    const items = first === second ? [{ product_id: first, qty: 1 }]
      : [{ product_id: first, qty: 1 }, { product_id: second, qty: 2 }]
    check(post('/api/web/cart/check', { items }, 'cart-check'), { 'кошик 200': (r) => r.status === 200 })
  })
  if (NP && Math.random() < 0.3) {
    pause()
    group('оформлення: місто', () => {
      // Кілька популярних міст — як у житті: майже всі запити йдуть із кешу довідника.
      check(get(`/api/web/delivery/cities?q=${encodeURIComponent(pick(CITIES))}`, 'np-cities'),
        { 'міста 200': (r) => r.status === 200 })
    })
  }
  pause()
}
