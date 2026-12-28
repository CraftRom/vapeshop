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

const names = (app) => [...app.document.querySelectorAll('section.listing article.product h3')].map((e) => e.textContent)
const pageLinks = (app) => [...app.document.querySelectorAll('.pagination a')].map((a) => a.getAttribute('href'))

test('every ?page=N shows its own products and plain links to the other pages', async () => {
  const seen = []
  for (const [page, count] of [[1, 24], [2, 24], [3, 12]]) {
    const app = mount({ path: '/catalog/1-ridyny' + (page > 1 ? `?page=${page}` : ''), routes })
    try {
      await waitFor(() => cards(app) === count, `page ${page}`)
      assert.deepEqual(pageLinks(app), ['/catalog/1-ridyny', '/catalog/1-ridyny?page=2', '/catalog/1-ridyny?page=3'])
      assert.equal(app.document.querySelector('.pagination [aria-current="page"]').textContent, String(page))
      if (page === 2) assert.match(app.document.querySelector('.load-more p').textContent, /Показано 25–48 з 60/)
      seen.push(...names(app))
    } finally { app.close() }
  }
  assert.equal(new Set(seen).size, 60)
})

test('a page link moves without a reload, "show more" continues from that page', async () => {
  const app = mount({ path: '/catalog/1-ridyny', routes })
  try {
    await waitFor(() => cards(app) === 24)
    byText(app.document, '.pagination a', '2').click()
    await waitFor(() => app.window.location.search === '?page=2' && names(app)[0] === 'Рідина №25')
    byText(app.document, '.load-more button', 'Показати ще 12').click()
    await waitFor(() => cards(app) === 36 && !app.document.querySelector('.load-more'))
    // Інший порядок — список спочатку, без старого номера сторінки.
    app.document.querySelector('.sort select').value = 'name'
    app.document.querySelector('.sort select').dispatchEvent(new app.window.Event('change', { bubbles: true }))
    await waitFor(() => app.window.location.search === '?sort=name' && cards(app) === 24)
    assert.equal(pageLinks(app)[1], '/catalog/1-ridyny?sort=name&page=2', 'page links keep the filters')
  } finally { app.close() }
})

test('a page that does not exist is the not-found page, like the server 404', async () => {
  for (const path of ['/catalog/1-ridyny?page=4', '/catalog?page=0', '/catalog?page=abc']) {
    const app = mount({ path, routes })
    try { await waitFor(() => byText(app.document, 'h1', 'Сторінку не знайдено'), path) } finally { app.close() }
  }
})

test('group text is on the first page only; a sold-out group says so', async () => {
  const text = { ...many, categories: [{ ...many.categories[0], description: 'Текст про рідини' }] }
  const textRoutes = (url) => url.pathname === '/api/public/catalog' ? response(text) : null
  const first = mount({ path: '/catalog/1-ridyny', routes: textRoutes })
  try {
    await waitFor(() => first.document.querySelector('.seo-text'))
    assert.equal(first.document.querySelector('.notice'), null)
  } finally { first.close() }
  const second = mount({ path: '/catalog/1-ridyny?page=2', routes: textRoutes })
  try {
    await waitFor(() => cards(second) === 24)
    assert.equal(second.document.querySelector('.seo-text'), null)
  } finally { second.close() }
  const empty = { ...many, products: many.products.map((p) => ({ ...p, stock: 0 })) }
  const sold = mount({ path: '/catalog/1-ridyny', routes: (url) => url.pathname === '/api/public/catalog' ? response(empty) : null })
  try { await waitFor(() => /немає товарів у наявності/.test(sold.document.querySelector('.notice')?.textContent || '')) } finally { sold.close() }
})
