// Етап 4: рейтинг і відгуки на сторінці товару, «З цим купують», оцінка покупок у кабінеті, воронка без cookies.
import test from 'node:test'
import assert from 'node:assert/strict'
import { byText, catalog, mount, response, type, waitFor } from './helpers.mjs'

const reviews = {
  count: 2, average: 4.5, distribution: { 5: 1, 4: 1, 3: 0, 2: 0, 1: 0 }, has_more: false,
  items: [
    { id: 1, rating: 5, author: 'Тарас Ш.', created_at: '2026-12-10T10:00:00Z', text: 'Смак яскравий.', reply: 'Дякуємо!', verified: true },
    { id: 2, rating: 4, author: 'Олена К.', created_at: '2026-12-01T10:00:00Z', text: '', reply: '', verified: true },
  ],
}
const funnelSteps = (calls) => calls.filter((c) => c.url.pathname === '/api/public/funnel').map((c) => c.body.step)

test('product page shows rating, reviews with the shop reply and products bought together', async () => {
  const app = mount({ path: '/product/7-ridyna', routes: (url) => {
    if (url.pathname === '/api/public/products/7/reviews') return response(reviews)
    if (url.pathname === '/api/public/related') return response({ together: [9, 8] })
    return null
  } })
  try {
    await waitFor(() => app.document.querySelector('.review-list'))
    const line = app.document.querySelector('.rating-line')
    assert.equal(line.getAttribute('href'), '#reviews')
    assert.match(line.textContent, /4,5.*2 відгуки/)
    assert.equal(app.document.querySelector('.rating-line .stars').getAttribute('aria-label'), 'Оцінка 4,5 з 5')
    assert.match(byText(app.document, '.review-list li', 'Тарас').textContent, /Відповідь магазину: Дякуємо!/)
    const bars = [...app.document.querySelectorAll('.review-bars dt')].map((d) => d.textContent)
    assert.deepEqual(bars, ['5 ★', '4 ★', '3 ★', '2 ★', '1 ★'])
    await waitFor(() => app.document.querySelector('#also-bought'))
    // Розпроданий товар 8 не радимо, навіть якщо його часто купували разом.
    const together = [...app.document.querySelector('#also-bought').parentElement.querySelectorAll('article.product h3')].map((h) => h.textContent)
    assert.deepEqual(together, ['Под-система Лайт'])
    assert.equal(app.calls.filter((c) => c.url.pathname === '/api/public/related').length, 1, 'one request for both blocks')
  } finally { app.close() }
})

test('funnel sends each step once per tab, without cookies, and nothing when the browser asks not to track', async () => {
  const app = mount({ path: '/product/7-ridyna' })
  try {
    await waitFor(() => app.document.querySelector('#product-title'))
    const add = byText(app.document, 'button', 'Додати в кошик')
    add.click(); add.click()
    await waitFor(() => funnelSteps(app.calls).includes('add_to_cart'))
    // Кроки — незалежні запити, тож порядок доставки не гарантований; важливо, що кожен рівно один раз.
    assert.deepEqual(funnelSteps(app.calls).sort(), ['add_to_cart', 'view_item', 'visit'])
    const beacon = app.calls.find((c) => c.url.pathname === '/api/public/funnel')
    assert.equal(beacon.method, 'POST')
    assert.match(beacon.body.visitor, /^[A-Za-z0-9_-]{16,64}$/)
    assert.equal(app.window.document.cookie, '')
  } finally { app.close() }
  const quiet = mount({ path: '/product/7-ridyna', setup: (window) => Object.defineProperty(window.navigator, 'globalPrivacyControl', { value: true }) })
  try {
    await waitFor(() => quiet.document.querySelector('#product-title'))
    await new Promise((r) => setTimeout(r, 50))
    assert.deepEqual(funnelSteps(quiet.calls), [])
  } finally { quiet.close() }
})

test('profile asks to rate received purchases and sends the review with CSRF', async () => {
  let sent = null
  const app = mount({ path: '/profile', routes: (url, method, body) => {
    if (url.pathname === '/api/web/session') return response({ account: { signed_in: true, has_session: true, name: 'Тарас' }, csrf: 'c'.repeat(48) })
    if (url.pathname === '/api/web/profile') return response({ account: { signed_in: true, name: 'Тарас' }, recent_orders: [], orders_count: 1, delivery: {} })
    if (url.pathname === '/api/web/reviews/pending') return response({ items: [{ order_id: 20, product_id: 7, name: catalog.products[0].name, photo: null }] })
    if (url.pathname === '/api/web/reviews' && method === 'POST') { sent = body; return response({ id: 1, status: 'pending' }, 201) }
    return null
  } })
  try {
    await waitFor(() => app.document.querySelector('.review-form'))
    const form = app.document.querySelector('.review-form form')
    form.dispatchEvent(new app.window.Event('submit', { bubbles: true, cancelable: true }))
    await waitFor(() => app.document.querySelector('.review-form [role="alert"]'))
    assert.match(app.document.querySelector('.review-form [role="alert"]').textContent, /Оберіть оцінку/)
    app.document.querySelectorAll('.star-input input')[3].click()
    type(app.window, app.document.querySelector('.review-form textarea'), 'Добрий смак, беру ще.')
    form.dispatchEvent(new app.window.Event('submit', { bubbles: true, cancelable: true }))
    await waitFor(() => sent)
    assert.deepEqual(sent, { order_id: 20, product_id: 7, rating: 4, text: 'Добрий смак, беру ще.' })
    const post = app.calls.find((c) => c.url.pathname === '/api/web/reviews' && c.method === 'POST')
    assert.equal(post.headers['X-CSRF-Token'], 'c'.repeat(48))
    await waitFor(() => /Дякуємо/.test(app.document.querySelector('[role="status"]')?.textContent || ''))
    assert.equal(app.document.querySelector('.review-form'), null)
  } finally { app.close() }
})

test('invite link from Telegram opens the form for that order, without a sign-in and without the key in the address', async () => {
  const token = 'k'.repeat(32)
  const sent = []
  const app = mount({ path: '/review#' + token, routes: (url, method, body) => {
    if (url.pathname === '/api/web/review-invites') { sent.push(body); return response({ items: [{ order_id: 20, product_id: 7, name: catalog.products[0].name, photo: null }] }) }
    if (url.pathname === '/api/web/review-invites/reviews') { sent.push(body); return response({ id: 1, status: 'pending' }, 201) }
    return null
  } })
  try {
    await waitFor(() => app.document.querySelector('.review-form'))
    assert.equal(app.window.location.href.includes(token), false)
    app.document.querySelectorAll('.star-input input')[4].click()
    app.document.querySelector('.review-form form').dispatchEvent(new app.window.Event('submit', { bubbles: true, cancelable: true }))
    await waitFor(() => /Дякуємо/.test(app.document.querySelector('#main [role="status"]')?.textContent || ''))
    assert.deepEqual(sent, [{ token }, { order_id: 20, product_id: 7, rating: 5, text: '', token }])
  } finally { app.close() }
  const opened = []
  const again = mount({ path: '/review#' + token, routes: (url, method, body) => {
    if (url.pathname !== '/api/web/review-invites') return null
    opened.push(body.token)
    return response({ items: [{ order_id: opened.length, product_id: 7, name: 'Замовлення ' + opened.length, photo: null }] })
  } })
  try {
    await waitFor(() => /Замовлення 1/.test(again.document.querySelector('.review-form')?.textContent || ''))
    again.window.location.hash = 'n'.repeat(32)
    await waitFor(() => /Замовлення 2/.test(again.document.querySelector('.review-form')?.textContent || ''))
    assert.deepEqual(opened, [token, 'n'.repeat(32)])
  } finally { again.close() }
  const expired = mount({ path: '/review' })
  try { await waitFor(() => /застаріло/.test(expired.document.querySelector('#main')?.textContent || '')) } finally { expired.close() }
})
