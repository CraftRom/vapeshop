import test from 'node:test'
import assert from 'node:assert/strict'
import { byText, catalog, mount, waitFor } from './helpers.mjs'

test('home shows categories and in-stock products from the API, header and bottom nav are present', async () => {
  const app = mount()
  try {
    await waitFor(() => app.document.querySelector('article.product') && app.document.querySelector('h1').textContent === 'Каталог Vapora')
    assert.equal(app.document.querySelector('h1').textContent, 'Каталог Vapora')
    assert.deepEqual([...app.document.querySelectorAll('.category-name')].map((e) => e.textContent), ['Рідини', 'Пристрої'])
    const names = [...app.document.querySelectorAll('article.product h3')].map((e) => e.textContent)
    assert.ok(names.includes('Рідина Ягоди 30 мл'))
    assert.ok(!names.includes('Рідина Мʼята 30 мл'), 'out-of-stock positions are not featured')
    assert.ok(app.document.querySelector('.logo sup').textContent === '18+')
    assert.equal(app.document.querySelectorAll('.bottom-nav a').length, 5)
    assert.ok(app.document.querySelector('a.skip[href="#main"]'))
  } finally { app.close() }
})

test('age gate blocks the first visit until confirmed and remembers the choice', async () => {
  const app = mount({ ageConfirmed: false })
  try {
    await waitFor(() => app.document.querySelector('[role="dialog"][aria-labelledby="age-title"]'))
    assert.ok(byText(app.document, 'a', 'Покинути сайт'))
    byText(app.document, 'button', 'Мені є 18 років').click()
    await waitFor(() => !app.document.querySelector('[aria-labelledby="age-title"]'))
    assert.equal(app.window.localStorage.getItem('vapora.age-confirmed'), 'true')
  } finally { app.close() }
})

test('adding to cart opens the mini-cart drawer and stores the line', async () => {
  const app = mount()
  try {
    await waitFor(() => byText(app.document, 'article.product', 'Ягоди'))
    byText(app.document, 'article.product', 'Ягоди').querySelector('.btn.primary').click()
    await waitFor(() => app.document.querySelector('.drawer'))
    assert.match(app.document.querySelector('#drawer-title').textContent, /Кошик · 1/)
    const lines = JSON.parse(app.window.localStorage.getItem('vapora.cart'))
    assert.deepEqual(lines.map((l) => [l.product_id, l.qty]), [[7, 1]])
    app.document.dispatchEvent(new app.window.KeyboardEvent('keydown', { key: 'Escape' }))
    await waitFor(() => !app.document.querySelector('.drawer'))
  } finally { app.close() }
})

test('category listing filters through URL params and keeps in-stock first', async () => {
  const app = mount({ path: '/catalog/1-ridyny' })
  try {
    await waitFor(() => app.document.querySelectorAll('article.product').length === 2)
    assert.equal(app.document.querySelector('.product h3').textContent, 'Рідина Ягоди 30 мл')
    byText(app.document, '.check', 'Акції').querySelector('input').click()
    await waitFor(() => app.document.querySelectorAll('article.product').length === 1)
    assert.equal(app.window.location.search, '?sale=1')
    assert.equal(app.document.querySelector('.product h3').textContent, 'Рідина Мʼята 30 мл')
  } finally { app.close() }
})

test('product page, search and unknown routes', async () => {
  const app = mount({ path: '/product/7-ridyna' })
  try {
    await waitFor(() => app.document.querySelector('#product-title'))
    assert.equal(app.document.querySelector('#product-title').textContent, catalog.products[0].name)
    await waitFor(() => /Рідина Ягоди 30 мл — Vapora/.test(app.document.title), 'page title')
  } finally { app.close() }
  const search = mount({ path: '/search?q=под' })
  try {
    await waitFor(() => search.document.querySelector('article.product'))
    assert.deepEqual([...search.document.querySelectorAll('article.product h3')].map((e) => e.textContent), ['Под-система Лайт'])
  } finally { search.close() }
  for (const path of ['/nope', '/product/999-x', '/catalog/1/2/3']) {
    const missing = mount({ path })
    try { await waitFor(() => byText(missing.document, 'h2', 'Сторінку не знайдено'), path) } finally { missing.close() }
  }
})
