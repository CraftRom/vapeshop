import test from 'node:test'
import assert from 'node:assert/strict'
import { byText, mount, response, type, waitFor } from './helpers.mjs'

// Етап 2 аудиту оформлення: підсумок перед кнопкою на телефоні, чернетка, клавіатура в списках,
// перевірка телефону при виході з поля, без нижньої панелі.
const QUOTE = { quote_token: 'a'.repeat(64), subtotal: '640.00', discount: '0.00', total: '640.00',
  items: [{ product_id: 7, qty: 2, name: 'Рідина Ягоди 30 мл', unit_price: '320.00', line_total: '640.00' }] }
const cart = { 'vapora.cart': [{ product_id: 7, qty: 2, price: '320.00', name: 'Рідина Ягоди 30 мл' }] }
const narrow = (window) => { window.matchMedia = (q) => ({ matches: q === '(max-width: 900px)', addEventListener() {}, removeEventListener() {} }) }
const CITIES = { items: [{ label: 'Київ', ref: 'c-kyiv' }, { label: 'Київець', ref: 'c-kyivets' }] }
const routes = (url) => {
  if (url.pathname === '/api/web/checkout/quote') return response(QUOTE)
  if (url.pathname === '/api/web/delivery/cities') return response(CITIES)
  if (url.pathname === '/api/web/delivery/warehouses') return response({ items: [{ ref: 'w1', city_ref: 'c-kyiv', label: 'Відділення №1' }] })
  return null
}
const key = (window, el, k) => el.dispatchEvent(new window.KeyboardEvent('keydown', { key: k, bubbles: true }))

test('on a phone the order summary and promo link sit inside the form, before the confirm button', async () => {
  const app = mount({ path: '/checkout', storage: cart, routes, setup: narrow })
  try {
    await waitFor(() => app.document.querySelector('.inline-summary .total'))
    const form = app.document.querySelector('form.checkout-form')
    const summary = form.querySelector('.inline-summary')
    const submit = form.querySelector('button[type="submit"]')
    assert.ok(summary.compareDocumentPosition(submit) & app.window.Node.DOCUMENT_POSITION_FOLLOWING, 'підсумок вище кнопки')
    assert.match(summary.textContent, /Рідина Ягоди 30 мл × 2/)
    assert.match(summary.textContent, /Разом/)
    assert.equal(app.document.querySelectorAll('.summary').length, 1, 'один екземпляр підсумку')
    assert.equal(app.document.querySelector('aside.summary'), null)
    assert.ok(byText(summary, 'button', 'Маю промокод'))
    assert.equal(app.document.querySelector('.bottom-nav'), null, 'на оформленні немає нижньої панелі')
  } finally { app.close() }
})

test('the form survives a reload in the same tab, without consent ticks, and is cleared after the order', async () => {
  let draft
  const app = mount({ path: '/checkout', storage: cart, routes })
  try {
    await waitFor(() => byText(app.document, 'button', 'Підтвердити замовлення'))
    type(app.window, app.document.getElementById('contact_surname'), 'Шевченко')
    type(app.window, app.document.getElementById('contact_phone'), '0501234567')
    app.document.getElementById('age_confirmed').click()
    await waitFor(() => /Шевченко/.test(app.window.sessionStorage.getItem('vapora.checkout-draft') || ''))
    draft = app.window.sessionStorage.getItem('vapora.checkout-draft')
    assert.ok(!/terms_accepted|age_confirmed/.test(draft), 'згоди не зберігаються')
  } finally { app.close() }
  const again = mount({ path: '/checkout', storage: cart, routes, setup: (window) => window.sessionStorage.setItem('vapora.checkout-draft', draft) })
  try {
    await waitFor(() => again.document.getElementById('contact_surname')?.value === 'Шевченко')
    assert.equal(again.document.getElementById('contact_phone').value, '0501234567')
    assert.equal(again.document.getElementById('age_confirmed').checked, false)
  } finally { again.close() }
  // Зіпсована чернетка не ламає сторінку.
  const broken = mount({ path: '/checkout', storage: cart, routes, setup: (window) => window.sessionStorage.setItem('vapora.checkout-draft', '{"form":{"city":42,"contact_name":"Тарас"}}') })
  try {
    await waitFor(() => broken.document.getElementById('contact_name')?.value === 'Тарас')
    assert.equal(broken.document.getElementById('city').value, '')
  } finally { broken.close() }
})

test('city suggestions can be chosen with the keyboard, which unlocks the branch list', async () => {
  const np = mount({ path: '/checkout', storage: cart, routes: (url) => url.pathname === '/api/public/site-config'
    ? response({ shop_name: 'Vapora', min_age: 18, delivery: { cost_from: '70', days: '1–3 дні', cod_percent: '2', cod_fixed: '20', courier_enabled: false, novaposhta_enabled: true }, contacts: {}, legal_ready: true })
    : routes(url) })
  try {
    await waitFor(() => byText(np.document, 'button', 'Підтвердити замовлення'))
    const city = np.document.getElementById('city')
    city.focus(); city.dispatchEvent(new np.window.FocusEvent('focusin', { bubbles: true }))
    type(np.window, city, 'Киї')
    await waitFor(() => np.document.querySelectorAll('#city-list [role="option"]').length === 2)
    key(np.window, city, 'ArrowDown'); key(np.window, city, 'ArrowDown')
    await waitFor(() => city.getAttribute('aria-activedescendant') === 'city-opt-1')
    key(np.window, city, 'ArrowUp')
    await waitFor(() => city.getAttribute('aria-activedescendant') === 'city-opt-0')
    assert.equal(np.document.getElementById('city-opt-0').getAttribute('aria-selected'), 'true')
    key(np.window, city, 'Enter')
    await waitFor(() => city.value === 'Київ' && !np.document.getElementById('city-list'))
    // Обране місто відкриває відділення: їх теж можна обрати з клавіатури.
    const address = np.document.getElementById('address')
    address.focus(); address.dispatchEvent(new np.window.FocusEvent('focusin', { bubbles: true }))
    await waitFor(() => np.document.querySelectorAll('#wh-list [role="option"]').length === 1)
    key(np.window, address, 'ArrowDown')
    await waitFor(() => address.getAttribute('aria-activedescendant') === 'wh-opt-0')
    key(np.window, address, 'Enter')
    await waitFor(() => address.value === 'Відділення №1')
    key(np.window, city, 'Escape')
  } finally { np.close() }
})

test('the phone is checked as soon as the buyer leaves the field', async () => {
  const app = mount({ path: '/checkout', storage: cart, routes })
  try {
    await waitFor(() => byText(app.document, 'button', 'Підтвердити замовлення'))
    const phone = app.document.getElementById('contact_phone')
    type(app.window, phone, '050 12')
    phone.dispatchEvent(new app.window.FocusEvent('focusout', { bubbles: true }))
    await waitFor(() => app.document.getElementById('contact_phone-error'))
    assert.equal(phone.getAttribute('aria-invalid'), 'true')
    type(app.window, phone, '050 123 45 67')
    await waitFor(() => !app.document.getElementById('contact_phone-error'))
    phone.dispatchEvent(new app.window.FocusEvent('focusout', { bubbles: true }))
    await new Promise((r) => setTimeout(r, 20))
    assert.equal(app.document.getElementById('contact_phone-error'), null)
  } finally { app.close() }
})

test('after a branch is chosen the form estimates delivery and warns about cash on delivery in a parcel locker', async () => {
  const prices = []
  const np = mount({ path: '/checkout', storage: cart, routes: (url, method, body) => {
    if (url.pathname === '/api/public/site-config') return response({ shop_name: 'Vapora', min_age: 18, delivery: { cost_from: '70', days: '1–3 дні', cod_percent: '2', cod_fixed: '20', courier_enabled: false, novaposhta_enabled: true }, contacts: {}, legal_ready: true })
    if (url.pathname === '/api/web/delivery/warehouses') return response({ items: [{ ref: 'p5', city_ref: 'c-kyiv', label: 'Поштомат №5', is_postomat: true }] })
    if (url.pathname === '/api/web/delivery/price') {
      if (typeof body === 'string') body = JSON.parse(body)
      prices.push(body)
      return response({ approximate: true, source: 'novaposhta', weight: 1, cost_from: 70, cost: 95, redelivery: body.payment_method === 'cod' ? 32 : 0 })
    }
    return routes(url)
  } })
  try {
    await waitFor(() => byText(np.document, 'button', 'Підтвердити замовлення'))
    const city = np.document.getElementById('city')
    city.focus(); city.dispatchEvent(new np.window.FocusEvent('focusin', { bubbles: true }))
    type(np.window, city, 'Киї')
    await waitFor(() => np.document.querySelectorAll('#city-list [role="option"]').length === 2)
    np.document.getElementById('city-opt-0').dispatchEvent(new np.window.MouseEvent('mousedown', { bubbles: true }))
    // Місто обране — вже є оцінка доставки за CityRef, сума — з каталогу на сервері, а не з браузера.
    await waitFor(() => prices.length > 0)
    assert.deepEqual(prices[0], { items: [{ product_id: 7, qty: 2 }], city_ref: 'c-kyiv', settlement_ref: '', method: 'warehouse', payment_method: 'cod' })
    const summary = () => np.document.querySelector('.summary').textContent
    await waitFor(() => /≈ 95/.test(summary()))
    assert.match(summary(), /Комісія за післяплату≈ 32/)
    assert.match(summary(), /Попередній розрахунок Нової пошти за вагою 1 кг/)
    assert.equal(np.document.querySelector('.postomat-cod'), null)

    const address = np.document.getElementById('address')
    address.focus(); address.dispatchEvent(new np.window.FocusEvent('focusin', { bubbles: true }))
    await waitFor(() => np.document.getElementById('wh-opt-0'))
    np.document.getElementById('wh-opt-0').dispatchEvent(new np.window.MouseEvent('mousedown', { bubbles: true }))
    await waitFor(() => np.document.querySelector('.postomat-cod'))
    assert.match(np.document.querySelector('.postomat-cod').textContent, /до відкриття комірки/)

    // Переказ на картку — попередження зникає, комісії за післяплату немає.
    np.document.querySelector('input[name="payment_method"][value="card"]').click()
    await waitFor(() => !np.document.querySelector('.postomat-cod') && prices.at(-1).payment_method === 'card')
    await waitFor(() => !/Комісія за післяплату/.test(summary()))
  } finally { np.close() }
})
