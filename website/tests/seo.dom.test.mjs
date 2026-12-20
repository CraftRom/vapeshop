// SEO на клієнті: сторінки субкатегорій, справжні посилання й теги <head> від сервера.
import test from 'node:test'
import assert from 'node:assert/strict'
import { byText, catalog, mount, response, waitFor } from './helpers.mjs'

const SERVER_HEAD = (title) => `<title>${title}</title>\n<meta name="description" content="Опис сервера" />\n<meta name="robots" content="index, follow" />\n<link rel="canonical" href="https://vapora.example/x" />\n<script type="application/ld+json">{"@type":"Product"}</script>\n`

test('subcategory has its own page with crawlable chip links and breadcrumbs', async () => {
  const app = mount({ path: '/catalog/1-ridyny/11-solovi' })
  try {
    await waitFor(() => app.document.querySelector('h1')?.textContent === 'Сольові', 'subcategory page heading')
    assert.equal(app.document.querySelectorAll('.product').length, 1, 'only the subcategory products')
    const chip = byText(app.document, 'a.chip', 'Сольові')
    assert.ok(chip, 'chips are real links, not buttons')
    assert.equal(chip.getAttribute('href'), '/catalog/1-ridyny/11-solovi')
    assert.equal(chip.getAttribute('aria-current'), 'page')
    assert.equal(byText(app.document, 'a.chip', 'Усі').getAttribute('href'), '/catalog/1-ridyny')
    assert.ok([...app.document.querySelectorAll('nav a')].some((a) => a.getAttribute('href') === '/catalog/1-ridyny'), 'breadcrumb back to the category')
  } finally { app.close() }
})

test('unknown subcategory is a not-found page and old ?sub= moves to the subcategory address', async () => {
  const missing = mount({ path: '/catalog/1-ridyny/99-nema' })
  try { await waitFor(() => /не знайдено/i.test(missing.document.querySelector('main')?.textContent || ''), 'not found') } finally { missing.close() }
  const old = mount({ path: '/catalog/1-ridyny?sub=11&sort=name' })
  try { await waitFor(() => old.window.location.pathname === '/catalog/1-ridyny/11-solovi' && old.window.location.search === '?sort=name', 'legacy filter moved to the page address') } finally { old.close() }
})

test('product breadcrumbs link to the brand page', async () => {
  const app = mount({ path: '/product/7-ridyna-iagody-30-ml' })
  try {
    await waitFor(() => [...app.document.querySelectorAll('nav a')].some((a) => a.getAttribute('href') === '/catalog/1-ridyny/11-solovi'), 'subcategory crumb')
  } finally { app.close() }
})

test('server tags stay on first load and are replaced from the server after navigation', async () => {
  const heads = []
  const routes = (url) => {
    if (url.pathname !== '/api/public/seo/head') return null
    heads.push(url.searchParams.get('path'))
    return new Response(SERVER_HEAD('Пристрої — купити | Vapora'), { headers: { 'content-type': 'text/html' } })
  }
  const app = mount({ path: '/catalog/1-ridyny', routes, setup: (window) => {
    // Як у продакшні: nginx уже вставив теги сервера.
    window.document.head.insertAdjacentHTML('beforeend', SERVER_HEAD('Рідини — SEO із сервера | Vapora'))
    window.document.querySelector('title').remove()
  } })
  try {
    await waitFor(() => app.document.querySelector('h1')?.textContent === 'Рідини')
    await new Promise((r) => setTimeout(r, 50))
    assert.equal(app.document.title, 'Рідини — SEO із сервера | Vapora', 'client does not overwrite the server title')
    assert.deepEqual(heads, [], 'no extra request on first load')
    app.window.history.pushState(null, '', '/catalog/2-prystroi')
    app.window.dispatchEvent(new app.window.PopStateEvent('popstate'))
    await waitFor(() => app.document.title === 'Пристрої — купити | Vapora', 'server head applied after navigation')
    await new Promise((r) => setTimeout(r, 100))
    assert.equal(app.document.title, 'Пристрої — купити | Vapora', 'page data loading later does not overwrite the server title')
    assert.deepEqual(heads, ['/catalog/2-prystroi'])
    assert.equal(app.document.querySelectorAll('title').length, 1)
    assert.equal(app.document.querySelectorAll('link[rel="canonical"]').length, 1)
    assert.equal(app.document.querySelectorAll('script[type="application/ld+json"]').length, 1)
  } finally { app.close() }
})
