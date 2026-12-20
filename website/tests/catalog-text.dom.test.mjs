// Текст категорії під товарами, товари лише з субкатегорією, «Повідомити про надходження».
import test from 'node:test'
import assert from 'node:assert/strict'
import { CSRF, byText, catalog, mount, response, type, waitFor } from './helpers.mjs'

const text = '## Як це працює\n\nОдноразка – **це** просто.\nДругий рядок\n\n- Vozol Gear\n- Elf Bar'
const withText = {
  ...catalog,
  categories: catalog.categories.map((c) => c.id === 1 ? { ...c, description: text } : c),
  subcategories: [...catalog.subcategories, { id: 12, name: 'DUKE', category_id: 1, count: 1, description: 'Текст **DUKE**' }],
  // Товар без category_id, лише з субкатегорією (так його дозволяє зберегти панель).
  products: [...catalog.products, { ...catalog.products[0], id: 10, name: 'Elf Bar DUKE', category_id: null, category_name: null, subcategory_id: 12, subcategory_name: 'DUKE' }],
}
const routes = (url) => url.pathname === '/api/public/catalog' ? response(withText) : null

test('category text renders as structured markdown below the products', async () => {
  const app = mount({ path: '/catalog/1-ridyny', routes })
  try {
    await waitFor(() => app.document.querySelector('.seo-text .prose h2'), 'markdown chunk rendered')
    const listing = app.document.querySelector('section.listing')
    const block = app.document.querySelector('.seo-text')
    assert.ok(listing.compareDocumentPosition(block) & app.window.Node.DOCUMENT_POSITION_FOLLOWING, 'text is after the listing')
    assert.equal(block.querySelector('.prose h2').textContent, 'Як це працює')
    assert.equal(block.querySelector('.prose strong').textContent, 'це')
    assert.ok(block.querySelector('.prose br'), 'single line break is kept')
    assert.equal(block.querySelectorAll('.prose li').length, 2)
    assert.ok(!app.document.querySelector('p.lead'), 'no wall of text above the products')
  } finally { app.close() }
})

test('products with only a subcategory are listed in its category and its chip', async () => {
  const app = mount({ path: '/catalog/1-ridyny?sub=12', routes })
  try {
    await waitFor(() => app.document.querySelectorAll('article.product').length === 1)
    assert.equal(app.document.querySelector('.product h3').textContent, 'Elf Bar DUKE')
    await waitFor(() => byText(app.document, '.seo-text h2', 'DUKE'), 'subcategory text replaces the category text')
  } finally { app.close() }
})

test('out-of-stock product offers a back-in-stock alert by phone', async () => {
  const app = mount({ path: '/product/8-ridyna?notify=1', routes: (url, method, body) => {
    if (url.pathname === '/api/web/stock-alerts' && method === 'GET') return response({ product_ids: [], telegram: false })
    if (url.pathname === '/api/web/stock-alerts' && method === 'POST') return response({ product_id: body.product_id, created: true, telegram: false, phone: '+380671234567' })
    return null
  } })
  try {
    await waitFor(() => app.document.querySelector('.stock-alert input[type=tel]'))
    type(app.window, app.document.querySelector('.stock-alert input'), '067 123 45 67')
    await waitFor(() => !app.document.querySelector('.stock-alert button[type=submit]').disabled)
    app.document.querySelector('.stock-alert button[type=submit]').click()
    await waitFor(() => app.document.querySelector('.stock-alert.is-on'))
    const post = app.calls.find((c) => c.method === 'POST' && c.url.pathname === '/api/web/stock-alerts')
    assert.deepEqual(post.body, { product_id: 8, phone: '067 123 45 67' })
    assert.equal(post.headers['X-CSRF-Token'], CSRF)
    assert.match(app.document.querySelector('.stock-alert.is-on').textContent, /067 123 45 67/)
    assert.deepEqual(JSON.parse(app.window.localStorage.getItem('vapora.stock-alerts')), [8])
  } finally { app.close() }
})
