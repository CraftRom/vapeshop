import test from 'node:test'
import assert from 'node:assert/strict'
import { byText, catalog, mount, response, waitFor } from './helpers.mjs'

test('home shows categories and in-stock products from the API, header and bottom nav are present', async () => {
  const app = mount()
  try {
    await waitFor(() => app.document.querySelector('article.product') && app.document.querySelector('h1').textContent === 'Каталог Vaporka')
    assert.equal(app.document.querySelector('h1').textContent, 'Каталог Vaporka')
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
    await waitFor(() => /Рідина Ягоди 30 мл — Vaporka/.test(app.document.title), 'page title')
  } finally { app.close() }
  const search = mount({ path: '/search?q=под' })
  try {
    await waitFor(() => search.document.querySelector('article.product'))
    assert.deepEqual([...search.document.querySelectorAll('article.product h3')].map((e) => e.textContent), ['Под-система Лайт'])
  } finally { search.close() }
  for (const path of ['/nope', '/product/999-x', '/catalog/1/2/3']) {
    const missing = mount({ path })
    try { await waitFor(() => byText(missing.document, 'h1', 'Сторінку не знайдено'), path) } finally { missing.close() }
  }
})

test('phone menu lists categories and help pages, closes on Escape and on navigation', async () => {
  const app = mount()
  try {
    await waitFor(() => app.document.querySelector('.menu-btn') && app.document.querySelector('.category-name'))
    const button = app.document.querySelector('.menu-btn')
    assert.equal(button.getAttribute('aria-expanded'), 'false')
    button.click()
    await waitFor(() => byText(app.document, '#mobile-menu a', 'Рідини'))
    assert.equal(button.getAttribute('aria-expanded'), 'true')
    const links = [...app.document.querySelectorAll('#mobile-menu a')].map((a) => a.textContent)
    for (const label of ['Усі товари', 'Рідини', 'Пристрої', 'Обране', 'Доставка', 'Контакти']) assert.ok(links.some((t) => t.includes(label)), label)
    assert.ok(app.document.documentElement.classList.contains('menu-open'))
    app.document.dispatchEvent(new app.window.KeyboardEvent('keydown', { key: 'Escape' }))
    await waitFor(() => !app.document.querySelector('#mobile-menu'))
    assert.ok(!app.document.documentElement.classList.contains('menu-open'))
    button.click()
    await waitFor(() => byText(app.document, '#mobile-menu a', 'Рідини'))
    byText(app.document, '#mobile-menu a', 'Рідини').click()
    await waitFor(() => !app.document.querySelector('#mobile-menu') && app.document.querySelector('h1')?.textContent === 'Рідини')
    const bottom = [...app.document.querySelectorAll('.bottom-nav a')].map((a) => a.getAttribute('href'))
    assert.deepEqual(bottom, ['/', '/catalog', '/favorites', '/cart', '/profile'])
  } finally { app.close() }
})

test('uploaded photos come as WebP copies sized for the slot (srcset), other URLs stay as they are', async () => {
  const withPhotos = { ...catalog, products: catalog.products.map((p, i) => ({ ...p, ...(i === 1 ? { stock: 3 } : {}), photo: i === 0 ? '/media/abc123.jpg' : i === 1 ? '/media/products/def456.jpg' : i === 2 ? 'https://cdn.example/x.png' : null })) }
  const app = mount({ routes: (url) => url.pathname === '/api/public/catalog' ? new Response(JSON.stringify(withPhotos), { headers: { 'content-type': 'application/json' } }) : null })
  try {
    await waitFor(() => app.document.querySelectorAll('article.product img').length === 3)
    const [local, folder, remote] = [...app.document.querySelectorAll('article.product img')]
    // Нові адреси з папкою сховища теж отримують WebP-копії.
    assert.equal(folder.getAttribute('src'), '/api/public/media/products/def456.jpg?w=960')
    assert.equal(local.getAttribute('src'), '/api/public/media/abc123.jpg?w=960')
    assert.match(local.getAttribute('srcset'), /\/api\/public\/media\/abc123\.jpg\?w=320 320w, \S+\?w=480 480w, .*1600w$/)
    // Картка 4-колонкової сітки на широкому екрані не ширша за 310px: браузер бере копію 320, а не 640.
    assert.match(local.getAttribute('sizes'), /calc\(50vw - 40px\).*min\(calc\(25vw - 50px\), 310px\)$/)
    // Перший ряд головної — перший екран (LCP): без lazy й з високим пріоритетом.
    assert.equal(local.getAttribute('loading'), 'eager')
    assert.equal(local.getAttribute('fetchpriority'), 'high')
    assert.equal(remote.getAttribute('src'), 'https://cdn.example/x.png')
    assert.equal(remote.getAttribute('srcset'), null)
  } finally { app.close() }
})

test('product cards keep names and links for search, but not their status, price and buttons in the snippet', async () => {
  const home = mount()
  try {
    await waitFor(() => home.document.querySelector('article.product'))
    assert.ok(home.document.querySelector('.grid.products[data-nosnippet] article.product a[href^="/product/"]'))
  } finally { home.close() }
  const list = mount({ path: '/catalog' })
  try {
    await waitFor(() => list.document.querySelector('article.product'))
    assert.equal(list.document.querySelector('.grid.products').hasAttribute('data-nosnippet'), false)
    const card = list.document.querySelector('article.product')
    for (const part of ['.stock', '.product-foot']) assert.ok(card.querySelector(part).hasAttribute('data-nosnippet'), part)
    assert.equal(card.querySelector('h3').closest('[data-nosnippet]'), null)
  } finally { list.close() }
})

test('product page shows specs, matching goods and, when sold out, a replacement first', async () => {
  const extra = { specs: [{ name: 'Опір', value: '0.8 Ом' }], companions: { products: [9, 404], categories: [{ name: 'Пристрої', path: '/catalog/2-prystroi' }] } }
  const routes = (url) => {
    const id = String(url).match(/\/api\/public\/products\/(\d+)$/)?.[1]
    return id ? response({ ...catalog.products.find((p) => p.id === Number(id)), ...extra }) : null
  }
  const headings = (app) => [...app.document.querySelectorAll('#main h2')].map((e) => e.textContent)
  const app = mount({ path: '/product/7-ridyna', routes })
  try {
    // Посилання на розділи приходять з товаром, а картки — лише коли завантажиться каталог.
    await waitFor(() => app.document.querySelector('[aria-labelledby="companions"] h3'))
    assert.equal(app.document.querySelector('.specs div').textContent, 'Опір0.8 Ом')
    const block = app.document.querySelector('[aria-labelledby="companions"]')
    assert.equal(block.querySelector('a.chip').getAttribute('href'), '/catalog/2-prystroi')
    assert.deepEqual([...block.querySelectorAll('h3')].map((e) => e.textContent), ['Под-система Лайт'])
  } finally { app.close() }
  const soldOut = mount({ path: '/product/8-ridyna', routes })
  try {
    await waitFor(() => soldOut.document.querySelector('#related') && soldOut.document.querySelector('#companions'))
    const order = headings(soldOut)
    assert.ok(order.includes('Схожі позиції'), order.join(' / '))
    assert.ok(order.indexOf('Схожі позиції') < order.indexOf('Характеристики'), order.join(' / '))
  } finally { soldOut.close() }
})
