import test from 'node:test'
import assert from 'node:assert/strict'
import { byText, catalog, mount, response, waitFor } from './helpers.mjs'

const many = {
  ...catalog,
  categories: [{ id: 1, name: 'Рідини', description: '', count: 60 }],
  products: Array.from({ length: 60 }, (_, i) => ({ ...catalog.products[0], id: 100 + i, name: `Рідина №${i + 1}`, stock: 3 })),
}
const routes = (url) => url.pathname === '/api/public/catalog' ? response(many) : null
const cards = (app) => app.document.querySelectorAll('section.listing article.product').length

test('long listing renders 24 cards, then more on request, and remembers it for the way back', async () => {
  const app = mount({ path: '/catalog/1-ridyny', routes })
  try {
    await waitFor(() => cards(app) === 24, 'first portion')
    assert.match(app.document.querySelector('.load-more p').textContent, /Показано 24 з 60/)
    byText(app.document, '.load-more button', 'Показати ще 24').click()
    await waitFor(() => cards(app) === 48, 'second portion')
    byText(app.document, '.load-more button', 'Показати ще 12').click()
    await waitFor(() => cards(app) === 60 && !app.document.querySelector('.load-more'), 'all shown, button gone')
    assert.equal(app.window.sessionStorage.getItem('vapora.shown:/catalog/1-ridyny'), '72')
  } finally { app.close() }
})

test('a filter change starts the list from the first portion again', async () => {
  const app = mount({ path: '/catalog/1-ridyny', routes })
  try {
    await waitFor(() => cards(app) === 24)
    byText(app.document, '.load-more button', 'Показати ще').click()
    await waitFor(() => cards(app) === 48)
    app.document.querySelector('.sort select').value = 'name'
    app.document.querySelector('.sort select').dispatchEvent(new app.window.Event('change', { bubbles: true }))
    await waitFor(() => app.window.location.search === '?sort=name' && cards(app) === 24, 'reset after sort')
  } finally { app.close() }
})
