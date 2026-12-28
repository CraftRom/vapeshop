import test from 'node:test'
import assert from 'node:assert/strict'
import { byText, config, mount, response, waitFor } from './helpers.mjs'

const post = { id: 3, slug: 'yak-obraty', title: 'Як обрати пристрій', excerpt: 'Короткий вступ', rubric: 'Поради', author_name: 'Редакція Vaporka',
  published_at: '2026-11-20T10:00:00Z', updated_at: '2026-11-21T10:00:00Z', reading_minutes: 3, cover_url: '', related: [],
  body: '## Перший крок\n\nТекст\n\n## Другий крок\n\n<script>window.hacked=true</script>\n\n[Погане](javascript:alert(1))\n\n[Каталог](/catalog)' }

test('blog article renders markdown safely with a table of contents', async () => {
  const app = mount({ path: '/blog/yak-obraty', routes: (url) => url.pathname === '/api/public/blog/yak-obraty' ? response({ ...post, canonical_slug: 'yak-obraty' }) : null })
  try {
    await waitFor(() => app.document.querySelector('.prose h2'), 'markdown chunk rendered')
    assert.equal(app.document.querySelector('h1').textContent, post.title)
    assert.equal(app.document.querySelectorAll('.toc li').length, 2)
    assert.ok(app.document.getElementById(app.document.querySelector('.toc a').getAttribute('href').slice(1)))
    assert.equal(app.document.querySelector('.prose script'), null)
    assert.equal(app.window.hacked, undefined)
    assert.ok(![...app.document.querySelectorAll('.prose a')].some((a) => /^javascript:/i.test(a.getAttribute('href') || '')))
  } finally { app.close() }
})

test('old blog slug redirects to the canonical address', async () => {
  const app = mount({ path: '/blog/old', routes: (url) => url.pathname === '/api/public/blog/old' ? response({ ...post, canonical_slug: 'yak-obraty' }) : url.pathname === '/api/public/blog/yak-obraty' ? response({ ...post, canonical_slug: 'yak-obraty' }) : null })
  try { await waitFor(() => app.window.location.pathname === '/blog/yak-obraty') } finally { app.close() }
})

test('blog list filters by rubric via the API', async () => {
  const app = mount({ path: '/blog', routes: (url) => url.pathname === '/api/public/blog' ? response({ items: [post], total: 1, rubrics: ['Поради', 'Новини'] }) : null })
  try {
    await waitFor(() => app.document.querySelector('a.post'))
    byText(app.document, 'button', 'Новини').click()
    await waitFor(() => app.calls.some((c) => c.url.pathname === '/api/public/blog' && c.url.searchParams.get('rubric') === 'Новини'))
  } finally { app.close() }
})

test('document pages come from the panel and warn when seller details are missing', async () => {
  const app = mount({ path: '/offer', routes: (url) => url.pathname === '/api/public/pages/offer' ? response({ key: 'offer', title: 'Публічна оферта', legal: true, seller_ready: false, body: '## 1. Загальні положення\n\nТекст оферти', updated_at: '2026-12-01T00:00:00Z' }) : null })
  try {
    await waitFor(() => app.document.querySelector('.article h1'))
    assert.equal(app.document.querySelector('.article h1').textContent, 'Публічна оферта')
    assert.ok(app.document.querySelector('.notice.warn'))
    assert.equal(app.document.querySelector('.chips a[aria-current="page"]').textContent, 'Оферта')
  } finally { app.close() }
})

test('contacts page uses site config; profile shows the guest panel without a session', async () => {
  const app = mount({ path: '/contacts' })
  try {
    await waitFor(() => app.document.querySelector('a[href^="tel:"]'))
    assert.equal(app.document.querySelector('a[href^="tel:"]').getAttribute('href'), 'tel:+380440000000')
    // Розділи «Питання» підвантажуються окремо від телефону: чекаємо їх, а не беремо знімок.
    await waitFor(() => app.document.querySelectorAll('.accordion details').length === 4 || null)
    assert.equal(app.document.querySelectorAll('.accordion details').length, 4)
  } finally { app.close() }
  const profile = mount({ path: '/profile' })
  try { await waitFor(() => byText(profile.document, 'h2', 'Вітаємо')) } finally { profile.close() }
})

test('signed-in profile lists own orders', async () => {
  const app = mount({ path: '/profile/orders', routes: (url) => {
    if (url.pathname === '/api/web/session') return response({ account: { signed_in: true, has_session: true, name: 'Олена' }, csrf: 'c'.repeat(48) })
    if (url.pathname === '/api/web/profile') return response({ account: { signed_in: true, name: 'Олена', email: 'o@example.com' }, orders_count: 1, recent_orders: [], delivery: {} })
    if (url.pathname === '/api/web/orders') return response({ items: [{ id: 5, status: 'shipped', status_label: 'Відправлено', total: '900.00', created_at: '2026-12-01T10:00:00Z', items: [{ name: 'Под-система Лайт', qty: 1 }] }], has_more: false })
    return null
  } })
  try {
    await waitFor(() => app.document.querySelector('.order-row'))
    assert.equal(app.document.querySelector('.order-row').getAttribute('href'), '/order/5')
    byText(app.document, 'button', 'Скасовані').click()
    await waitFor(() => !app.document.querySelector('.order-row'))
  } finally { app.close() }
})

test('blog switched off in the panel disappears from the menu and its address', async () => {
  const app = mount({ path: '/blog', routes: (url) => url.pathname === '/api/public/site-config' ? response({ ...config, blog_enabled: false }) : null })
  try {
    await waitFor(() => app.document.querySelector('.empty h1')?.textContent === 'Сторінку не знайдено', 'blog route must become 404')
    assert.equal([...app.document.querySelectorAll('.main-nav a')].some((a) => a.getAttribute('href') === '/blog'), false)
    app.document.querySelector('.menu-btn').click()
    await waitFor(() => app.document.querySelector('#mobile-menu'))
    assert.equal([...app.document.querySelectorAll('#mobile-menu a')].some((a) => a.getAttribute('href') === '/blog'), false)
    assert.equal(app.calls.some((c) => c.url.pathname.startsWith('/api/public/blog')), false)
  } finally { app.close() }
})

test('Google login replaces the initial guest state without a reload', async () => {
  const account = { signed_in: true, has_session: true, name: 'Олена', email: 'test@example.com' }
  let login
  const app = mount({ path: '/login', setup: window => {
    window.google = { accounts: { id: { initialize: args => { login = args.callback }, renderButton() {} } } }
  }, routes: url => {
    if (url.pathname === '/api/public/site-config') return response({ ...config, google_client_id: 'qa' })
    if (url.pathname === '/api/web/auth/google') return response({ account })
    if (url.pathname === '/api/web/profile') return response({ account, recent_orders: [], delivery: {}, orders_count: 0 })
  } })
  try {
    await waitFor(() => login)
    await login({ credential: 'test-only' })
    await waitFor(() => byText(app.document, 'h2', 'Вітаємо, Олена'))
    assert.equal(app.window.location.pathname, '/profile')
  } finally { app.close() }
})
