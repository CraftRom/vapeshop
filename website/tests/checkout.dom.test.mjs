import test from 'node:test'
import assert from 'node:assert/strict'
import { CSRF, config, byText, mount, response, type, waitFor } from './helpers.mjs'

const QUOTE = { quote_token: 'a'.repeat(64), subtotal: '640.00', discount: '0.00', total: '640.00',
  items: [{ product_id: 7, qty: 2, name: 'Рідина Ягоди 30 мл', unit_price: '320.00', line_total: '640.00' }] }
const cart = { 'vapora.cart': [{ product_id: 7, qty: 2, price: '320.00', name: 'Рідина Ягоди 30 мл' }] }

function fill(app) {
  const $ = (id) => app.document.getElementById(id)
  type(app.window, $('contact_surname'), 'Шевченко')
  type(app.window, $('contact_name'), 'Тарас')
  type(app.window, $('contact_phone'), '0501234567')
  type(app.window, $('city'), 'Київ')
  type(app.window, $('address'), 'Відділення №1')
  $('age_confirmed').click()
}

test('checkout validates the form before any order request', async () => {
  const app = mount({ path: '/checkout', storage: cart, routes: (url) => url.pathname === '/api/web/checkout/quote' ? response(QUOTE) : null })
  try {
    await waitFor(() => byText(app.document, 'button', 'Підтвердити замовлення'))
    assert.equal(app.document.querySelector('.steps'), null, 'псевдокроків-якорів більше немає')
    // Оферта — текстом над кнопкою, як у Mini App, без окремої галочки.
    assert.equal(app.document.getElementById('terms_accepted'), null)
    const consent = app.document.querySelector('.legal-consent')
    assert.ok(consent && [...consent.querySelectorAll('a')].map((a) => a.getAttribute('href')).join() === '/offer,/privacy,/returns')
    byText(app.document, 'button', 'Підтвердити замовлення').click()
    await waitFor(() => app.document.querySelector('[aria-invalid="true"]'))
    assert.equal(app.document.activeElement.id, 'contact_surname')
    assert.ok(!app.calls.some((c) => c.url.pathname === '/api/web/checkout'))
    // Воронка дізнається лише назви полів з помилкою — по одному разу на вкладку, без вмісту.
    const errors = () => app.calls.filter((c) => c.url.pathname === '/api/public/funnel' && c.body.step === 'field_error')
    await waitFor(() => errors().length === 6)
    assert.deepEqual(errors().map((c) => c.body.field).sort(), ['address', 'age', 'city', 'name', 'phone', 'surname'])
    assert.ok(errors().every((c) => c.body.channel === 'site' && Object.keys(c.body).sort().join() === 'channel,field,step,visitor'))
    type(app.window, app.document.getElementById('contact_phone'), '123')
    byText(app.document, 'button', 'Підтвердити замовлення').click()
    await new Promise((r) => setTimeout(r, 30))
    assert.equal(errors().length, 6, 'повтор помилки того самого поля не надсилається')
  } finally { app.close() }
})

test('guest checkout sends the server quote with CSRF and an idempotency key, then shows the order', async () => {
  let order = null
  const app = mount({ path: '/checkout', storage: cart, routes: (url, method, body) => {
    if (url.pathname === '/api/web/checkout/quote') return response(QUOTE)
    if (url.pathname === '/api/web/checkout' && method === 'POST') { order = body; return response({ order_id: 41, total: '640.00', payment_method: 'cod' }) }
    if (url.pathname === '/api/web/orders/41') return response({ id: 41, status: 'new', status_label: 'Нове', total: '640.00', subtotal: '640.00', discount: '0.00', created_at: '2026-12-04T10:00:00Z', items: [{ name: 'Рідина Ягоди 30 мл', qty: 2, price: '320.00' }], city: 'Київ', address: 'Відділення №1', payment_method: 'cod' })
    return null
  } })
  try {
    await waitFor(() => byText(app.document, 'button', 'Підтвердити замовлення на'))
    fill(app)
    byText(app.document, 'button', 'Підтвердити замовлення').click()
    await waitFor(() => app.window.location.pathname === '/order/41')
    const call = app.calls.find((c) => c.url.pathname === '/api/web/checkout')
    assert.equal(call.headers['X-CSRF-Token'], CSRF)
    assert.equal(order.quote_token, QUOTE.quote_token)
    assert.match(order.checkout_key, /^web-[0-9a-f]{32}$/)
    assert.equal(order.contact_phone, '0501234567')
    assert.ok(!app.calls.some(call => call.url.pathname === '/api/web/checkout/defaults'))
    assert.equal(order.age_confirmed, true)
    assert.equal(order.terms_accepted, true)
    assert.equal(app.window.localStorage.getItem('vapora.cart'), '[]')
    await waitFor(() => byText(app.document, '.eyebrow', 'Дякуємо'))
    await waitFor(() => app.document.querySelector('.stages li[aria-current="step"]'), 'order stages')
  } finally { app.close() }
})

test('a stale quote (409) is recalculated instead of placing the order', async () => {
  let quotes = 0
  const app = mount({ path: '/checkout', storage: cart, routes: (url, method) => {
    if (url.pathname === '/api/web/checkout/quote') { quotes += 1; return response({ ...QUOTE, total: quotes > 1 ? '600.00' : '640.00' }) }
    if (url.pathname === '/api/web/checkout' && method === 'POST') return response({ detail: 'Ціна змінилася' }, 409)
    return null
  } })
  try {
    await waitFor(() => byText(app.document, 'button', 'Підтвердити замовлення на'))
    fill(app)
    byText(app.document, 'button', 'Підтвердити замовлення').click()
    await waitFor(() => app.document.getElementById('checkout-failure'))
    assert.match(app.document.getElementById('checkout-failure').textContent, /Ціна змінилася/)
    await waitFor(() => quotes === 2)
    assert.equal(app.window.location.pathname, '/checkout')
  } finally { app.close() }
})

test('cart page warns about changed stock and blocks checkout', async () => {
  const app = mount({ path: '/cart', storage: cart, routes: (url) => url.pathname === '/api/web/cart/check'
    ? response({ items: [{ product_id: 7, qty: 2, available: true, stock: 1, price: '320.00', name: 'Рідина Ягоди 30 мл' }] }) : null })
  try {
    await waitFor(() => app.document.querySelector('.notice.warn'))
    assert.equal(byText(app.document, 'a', 'Оформити замовлення').getAttribute('aria-disabled'), 'true')
  } finally { app.close() }
})

test('shipping campaign shows missing units in the cart and free delivery on a qualifying quote', async () => {
  const offer = { id: 1, title: 'Літня акція', categories: ['Рідини'], min_qty: 3, qty: 2, min_amount: 0,
    missing_qty: 1, missing_amount: '0.00', earned: false, ends_on: '2099-06-30' }
  for (const path of ['/cart', '/checkout']) {
    const app = mount({ path, storage: cart, routes: url => {
      if (url.pathname === '/api/web/cart/check') return response({ items: [], shipping_offers: [offer] })
      if (url.pathname === '/api/web/checkout/quote') return response({ ...QUOTE,
        shipping_offers: [{ ...offer, min_qty: 2, earned: true, missing_qty: 0 }] })
      return null
    } })
    try {
      await waitFor(() => app.document.querySelector('.shipping-reward'))
      const card = app.document.querySelector('.shipping-reward')
      assert.match(card.textContent, /Рідини/)
      if (path === '/cart') {
        assert.match(card.textContent, /Додайте ще 1 шт/)
        assert.equal(card.querySelector('progress').value, 2 / 3)
      } else {
        assert.match(card.textContent, /Доставка за рахунок магазину/)
        assert.equal(byText(app.document, 'dt', 'Доставка').nextElementSibling.textContent, '0 грн')
      }
    } finally { app.close() }
  }
})

test('changing the settlement clears a previously chosen warehouse', async () => {
  const app = mount({ path: '/checkout', storage: cart, routes: (url) => {
    switch (url.pathname) {
      case '/api/public/site-config': return response({ ...config, delivery: { ...config.delivery, novaposhta_enabled: true } })
      case '/api/web/checkout/quote': return response(QUOTE)
      case '/api/web/delivery/cities': return response({ items: [{ settlement_ref: 's1', label: 'Село' }] })
      case '/api/web/delivery/warehouses': return response({ items: [{ ref: 'w1', city_ref: 'c1', label: 'Відділення №1' }] })
      default: return null
    }
  } })
  try {
    const find = (selector) => app.document.querySelector(selector)
    const pick = (selector) => find(selector).dispatchEvent(new app.window.MouseEvent('mousedown', { bubbles: true }))
    await waitFor(() => find('#city'))
    type(app.window, find('#city'), 'Село')
    await waitFor(() => find('#city-list li'))
    pick('#city-list li')
    find('#address').focus()
    await waitFor(() => find('#wh-list li'))
    pick('#wh-list li')
    await waitFor(() => find('#address').value === 'Відділення №1')
    type(app.window, find('#city'), 'Київ')
    assert.equal(find('#address').value, '')
  } finally { app.close() }
})

test('late order defaults never combine a new city with the last warehouse', async () => {
  let resolveDefaults
  const app = mount({ path: '/checkout', storage: cart, routes: url => {
    if (url.pathname === '/api/public/site-config') return response({ ...config, delivery: { ...config.delivery, novaposhta_enabled: true } })
    if (url.pathname === '/api/web/checkout/quote') return response(QUOTE)
    if (url.pathname === '/api/web/delivery/cities') return response({ items: [{ ref: 'kyiv', label: 'Київ' }] })
    if (url.pathname === '/api/web/session') return response({ csrf: CSRF, account: { has_session: true, signed_in: false } })
    if (url.pathname === '/api/web/checkout/defaults') return new Promise(resolve => { resolveDefaults = resolve })
  } })
  try {
    const find = sel => app.document.querySelector(sel)
    await waitFor(() => resolveDefaults && find('#city'))
    type(app.window, find('#city'), 'Київ')
    await waitFor(() => find('#city-list li'))
    find('#city-list li').dispatchEvent(new app.window.MouseEvent('mousedown', { bubbles: true }))
    await waitFor(() => !find('#city-list'))
    resolveDefaults(response({ contact_name: 'Іван', city: 'Львів', delivery_city_ref: 'lviv',
      delivery_warehouse_ref: 'lviv1', address: 'Відділення №1, Львів' }))
    await waitFor(() => find('#contact_name').value === 'Іван')
    assert.equal(find('#city').value, 'Київ')
    assert.equal(find('#address').value, '')
  } finally { app.close() }
})

test('confirmed checkout after lost response releases the key for the next order', async () => {
  const app = mount({ path: '/checkout', storage: cart, routes: url => {
    if (url.pathname === '/api/web/checkout/quote') return response(QUOTE)
    if (url.pathname === '/api/web/checkout') throw new TypeError('Network disconnected')
    if (url.pathname === '/api/web/checkout/status') return response({ found: true, order_id: 41 })
  } })
  try {
    await waitFor(() => byText(app.document, 'button', 'Підтвердити замовлення'))
    fill(app)
    byText(app.document, 'button', 'Підтвердити замовлення').click()
    await waitFor(() => app.window.location.pathname === '/order/41')
    assert.equal(app.window.sessionStorage.getItem('vapora.checkout-key'), null)
  } finally { app.close() }
})

test('a rejected promo can be corrected on the same checkout page', async () => {
  const app = mount({ path: '/checkout', storage: cart, routes: (url, method, body) => {
    if (url.pathname === '/api/web/checkout/quote') return body.promo_code === 'BAD'
      ? response({ detail: 'Неправильний код' }, 409) : response(QUOTE)
  } })
  try {
    const input = () => app.document.querySelector('#promo')
    await waitFor(() => byText(app.document, 'button', 'Підтвердити замовлення'))
    assert.equal(input(), null, 'поле промокоду сховане за посиланням')
    byText(app.document, 'button', 'Маю промокод').click()
    await waitFor(() => input())
    type(app.window, input(), 'BAD')
    byText(app.document, 'button', 'Застосувати').click()
    await waitFor(() => app.document.querySelector('.summary [role=alert]'))
    assert.ok(input())
    type(app.window, input(), '')
    byText(app.document, 'button', 'Застосувати').click()
    await waitFor(() => byText(app.document, 'button', 'Підтвердити замовлення'))
  } finally { app.close() }
})

test('the order page never restores withdrawn payment details from an earlier response', async () => {
  const app = mount({ path: '/order/41', setup: window => {
    window.sessionStorage.setItem('vapora.order-41', JSON.stringify({ card_number: 'withdrawn', card_holder: 'old holder' }))
  }, routes: url => url.pathname === '/api/web/orders/41' ? response({
    id: 41, status: 'new', payment_method: 'card', items: [], total: '640.00', subtotal: '640.00',
    card_number: null, card_holder: null,
  }) : null })
  try {
    await waitFor(() => byText(app.document, 'h2', 'Деталі'))
    assert.doesNotMatch(app.document.body.textContent, /withdrawn|old holder/)
  } finally { app.close() }
})

test('previous courier address is never silently restored as a warehouse', async () => {
  for (const courier_enabled of [true, false]) {
    const app = mount({ path: '/checkout', storage: cart, routes: url => {
      if (url.pathname === '/api/public/site-config') return response({ ...config, delivery: { ...config.delivery, courier_enabled } })
      if (url.pathname === '/api/web/session') return response({ csrf: CSRF, account: { has_session: true } })
      if (url.pathname === '/api/web/checkout/quote') return response(QUOTE)
      if (url.pathname === '/api/web/checkout/defaults') return response({
        contact_name: 'Олена', city: 'Київ', address: 'вул. Хрещатик, 1', delivery_method: 'courier',
      })
    } })
    try {
      await waitFor(() => app.document.querySelector('#contact_name')?.value === 'Олена')
      assert.equal(app.document.querySelector('#address').value, courier_enabled ? 'вул. Хрещатик, 1' : '')
      if (courier_enabled) assert.ok(app.document.querySelector('input[value=courier]').checked)
    } finally { app.close() }
  }
})

test('an unconfirmed checkout keeps the cart, draft and key until the order is found', async () => {
  let found = false
  const app = mount({ path: '/checkout', storage: cart, routes: url => {
    if (url.pathname === '/api/web/checkout/quote') return response(QUOTE)
    if (url.pathname === '/api/web/checkout') return found ? response({}, 502) : new Response('<html>maintenance</html>')
    if (url.pathname === '/api/web/checkout/status') return response(found ? { found, order_id: 42 } : { found })
  } })
  try {
    const submit = () => byText(app.document, 'button', 'Підтвердити замовлення')
    await waitFor(submit)
    fill(app)
    submit().click()
    await waitFor(() => app.document.getElementById('checkout-failure'))
    assert.equal(app.window.location.pathname, '/checkout')
    assert.ok(app.window.sessionStorage.getItem('vapora.checkout-draft'))
    assert.deepEqual(JSON.parse(app.window.localStorage.getItem('vapora.cart')), cart['vapora.cart'])
    const key = app.window.sessionStorage.getItem('vapora.checkout-key')
    assert.ok(key)
    found = true
    submit().click()
    await waitFor(() => app.window.location.pathname === '/order/42')
    const calls = app.calls.filter(c => c.url.pathname === '/api/web/checkout')
    assert.deepEqual(calls.map(c => c.body.checkout_key), [key, key])
    const checks = app.calls.filter(c => c.url.pathname === '/api/web/checkout/status')
    assert.deepEqual(checks.map(c => c.url.searchParams.get('checkout_key')), [key, key])
    assert.equal(app.window.localStorage.getItem('vapora.cart'), '[]')
    assert.equal(app.window.sessionStorage.getItem('vapora.checkout-key'), null)
  } finally { app.close() }
})

test('checkout with blocked session storage can retry with the same key', async () => {
  const keys = []
  const app = mount({ path: '/checkout', storage: cart, setup: window => {
    Object.defineProperty(window, 'sessionStorage', { get() { throw new Error('blocked') } })
  }, routes: (url, method, body) => {
    if (url.pathname === '/api/web/checkout/quote') return response(QUOTE)
    if (url.pathname === '/api/web/checkout') {
      keys.push(body.checkout_key)
      return keys.length === 1 ? response({}, 503) : response({ order_id: 42 })
    }
    if (url.pathname === '/api/web/checkout/status') return response({ found: false })
  } })
  try {
    const submit = () => byText(app.document, 'button', 'Підтвердити замовлення')
    await waitFor(submit)
    fill(app)
    submit().click()
    await waitFor(() => app.document.getElementById('checkout-failure'))
    submit().click()
    await waitFor(() => app.window.location.pathname === '/order/42')
    assert.match(keys[0], /^web-[a-f0-9]{32}$/)
    assert.deepEqual(keys, [keys[0], keys[0]])
  } finally { app.close() }
})

test('a double submit sends one order and preserves a newer cart from another tab', async () => {
  let finish
  const app = mount({ path: '/checkout', storage: cart, routes: url => {
    if (url.pathname === '/api/web/checkout/quote') return response(QUOTE)
    if (url.pathname === '/api/web/checkout') return new Promise(resolve => { finish = resolve })
  } })
  try {
    await waitFor(() => byText(app.document, 'button', 'Підтвердити замовлення на'))
    fill(app)
    const form = app.document.querySelector('form.checkout-form')
    form.requestSubmit()
    form.requestSubmit()
    await waitFor(() => finish)
    assert.equal(app.calls.filter(c => c.url.pathname === '/api/web/checkout').length, 1)
    const next = JSON.stringify([{ product_id: 9, qty: 1, price: '900.00', name: 'Лайт' }])
    app.window.localStorage.setItem('vapora.cart', next)
    app.window.dispatchEvent(new app.window.StorageEvent('storage', { key: 'vapora.cart', newValue: next }))
    finish(response({ order_id: 43 }))
    await waitFor(() => app.window.location.pathname === '/order/43')
    assert.equal(app.window.localStorage.getItem('vapora.cart'), next)
  } finally { app.close() }
})
