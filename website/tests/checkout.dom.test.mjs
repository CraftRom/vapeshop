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
  $('terms_accepted').click()
}

test('checkout validates the form before any order request', async () => {
  const app = mount({ path: '/checkout', storage: cart, routes: (url) => url.pathname === '/api/web/checkout/quote' ? response(QUOTE) : null })
  try {
    await waitFor(() => byText(app.document, 'button', 'Підтвердити замовлення'))
    assert.equal(app.document.querySelectorAll('.steps .chip').length, 4)
    byText(app.document, 'button', 'Підтвердити замовлення').click()
    await waitFor(() => app.document.querySelector('[aria-invalid="true"]'))
    assert.equal(app.document.activeElement.id, 'contact_surname')
    assert.ok(!app.calls.some((c) => c.url.pathname === '/api/web/checkout'))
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
