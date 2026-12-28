import test from 'node:test'
import assert from 'node:assert/strict'
import { catalog, mount, response, waitFor } from './helpers.mjs'

// Етап 5 дизайну: продаючий перший екран, фото категорій, липка панель покупки.
const withPhotos = {
  ...catalog,
  products: catalog.products.map((p, i) => ({ ...p, photo: `/media/products/${p.id}-abc${i}.jpg` })),
}
const photoRoutes = (url) => url.pathname === '/api/public/catalog' ? response(withPhotos) : null

test('hero shows delivery, payment and in-stock facts, and a collage of real product photos', async () => {
  const app = mount({ routes: photoRoutes })
  try {
    await waitFor(() => app.document.querySelector('.hero-art.shots'))
    const perks = [...app.document.querySelectorAll('.hero-perks li')].map((li) => li.textContent)
    assert.deepEqual(perks, ['Нова пошта по Україні: 1–3 дні', 'Оплата при отриманні або на картку', '2 позиції у наявності'])
    const shots = [...app.document.querySelectorAll('.hero-art .shot img')]
    // лише товари в наявності; фото з WebP-копіями й без lazy-проблем на телефоні
    assert.equal(shots.length, 2)
    assert.ok(shots.every((img) => img.getAttribute('loading') === 'lazy' && img.getAttribute('alt') === ''))
    assert.match(shots[0].getAttribute('src'), /^\/api\/public\/media\/products\/7-abc0\.jpg\?w=/)
    assert.equal(app.document.querySelector('.hero-art').getAttribute('aria-hidden'), 'true')
  } finally { app.close() }
})

test('without product photos the hero keeps the shop name and the facts still have their lines', async () => {
  const app = mount()
  try {
    await waitFor(() => app.document.querySelector('article.product'))
    assert.equal(app.document.querySelector('.hero-art span').textContent, 'Vaporka')
    assert.equal(app.document.querySelectorAll('.hero-perks li').length, 3)
    // плитка категорії без фото — перша літера, як раніше
    assert.equal(app.document.querySelector('.category .category-mark').textContent, 'Р')
  } finally { app.close() }
})

test('category tiles use the photo of an in-stock product of that category', async () => {
  const app = mount({ path: '/catalog', routes: photoRoutes })
  try {
    await waitFor(() => app.document.querySelector('.category .photo-mark img'))
    const covers = [...app.document.querySelectorAll('.category')].map((tile) => tile.querySelector('.photo-mark img')?.getAttribute('src') || '')
    // Рідини: «Ягоди» (id 7) у наявності, «Мʼята» (id 8) ні; Пристрої: id 9
    assert.match(covers[0], /products\/7-abc0\.jpg/)
    assert.match(covers[1], /products\/9-abc2\.jpg/)
  } finally { app.close() }
})

test('product page has a hidden sticky buy bar for phones, and none when out of stock', async () => {
  const app = mount({ path: '/product/7-ridyna' })
  try {
    await waitFor(() => app.document.querySelector('#product-title'))
    const bar = app.document.querySelector('.sticky-buy')
    assert.ok(bar, 'sticky bar is rendered')
    // поки основна кнопка видна, панель прихована й недоступна з клавіатури
    assert.equal(bar.getAttribute('aria-hidden'), 'true')
    assert.ok(bar.hasAttribute('inert'))
    assert.match(bar.textContent, /320/)
    assert.equal(bar.querySelector('.btn.primary').textContent, 'У кошик')
  } finally { app.close() }
  const sold = mount({ path: '/product/8-ridyna' })
  try {
    await waitFor(() => sold.document.querySelector('#product-title'))
    assert.equal(sold.document.querySelector('.sticky-buy'), null)
  } finally { sold.close() }
})
