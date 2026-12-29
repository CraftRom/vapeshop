// Анімації сайту: вони не повинні ні затримувати дію, ні ламати її без
// анімаційних API, а prefers-reduced-motion вимикає їх зовсім.
import test from 'node:test'
import assert from 'node:assert/strict'
import { byText, mount, waitFor } from './helpers.mjs'

/** Браузер з Web Animations: фіксуємо, що анімується, і даємо «закінчити» політ. */
function withAnimations(flights) {
  return (window) => {
    window.HTMLElement.prototype.animate = function (keyframes, options) {
      const flight = { element: this, keyframes, options, onfinish: null }
      flights.push(flight)
      return flight
    }
    // jsdom не має розкладки: фото картки й мініатюра в кошику отримують розміри.
    window.HTMLElement.prototype.getBoundingClientRect = function () {
      const thumb = this.classList.contains('thumb')
      return { left: thumb ? 900 : 100, top: thumb ? 120 : 300, width: thumb ? 72 : 240, height: thumb ? 72 : 240, right: 0, bottom: thumb ? 192 : 540 }
    }
  }
}
const reduced = (window) => { window.matchMedia = (q) => ({ matches: q.includes('reduce'), media: q, addEventListener() {}, removeEventListener() {} }) }

test('add to cart: the drawer opens at once and the product photo flies into its line', async () => {
  const flights = []
  const app = mount({ setup: withAnimations(flights) })
  try {
    await waitFor(() => byText(app.document, 'article.product', 'Ягоди'))
    byText(app.document, 'article.product', 'Ягоди').querySelector('.btn.primary').click()
    // Кошик відкривається одразу, анімація дію не затримує.
    await waitFor(() => app.document.querySelector('.drawer-overlay .drawer'))
    assert.ok(!app.document.querySelector('.drawer-overlay').classList.contains('leaving'))
    // The short badge animation can finish before the later flight lands.
    await waitFor(() => app.document.querySelector('.header-links .count.bump'), 'cart count animates')
    // Підсвітка — наступний рендер після відкриття: рядок спершу зʼявляється без неї.
    await waitFor(() => app.document.querySelector('.drawer [data-line="7"].added'), 'the added line is highlighted')
    const line = app.document.querySelector('.drawer [data-line="7"]')
    // Політ стартує, коли панель виїхала.
    await waitFor(() => app.document.querySelector('.fly'), 'flying copy appears')
    const flight = flights.find((f) => f.element.classList.contains('fly'))
    const last = flight.keyframes.at(-1).transform
    assert.match(last, /translate\(716px, -264px\) scale\(0\.3\)/, 'lands on the line thumbnail')
    flight.onfinish()
    assert.equal(app.document.querySelector('.fly'), null, 'the copy is removed after landing')
    assert.ok(line.classList.contains('landed'))
  } finally { app.close() }
})

test('closing the drawer plays the exit animation, then unmounts it', async () => {
  const app = mount({ storage: { 'vapora.cart': [{ product_id: 7, qty: 1, price: '320.00', name: 'Рідина Ягоди 30 мл' }] } })
  try {
    await waitFor(() => byText(app.document, '.header-links button', 'Кошик'))
    byText(app.document, '.header-links button', 'Кошик').click()
    await waitFor(() => app.document.querySelector('.drawer'))
    assert.ok(!app.document.querySelector('.drawer .line.added'), 'opened from the header — nothing to highlight')
    app.document.dispatchEvent(new app.window.KeyboardEvent('keydown', { key: 'Escape' }))
    await waitFor(() => app.document.querySelector('.drawer-overlay.leaving'), 'leaving state is rendered first')
    await waitFor(() => !app.document.querySelector('.drawer'))
  } finally { app.close() }
})

test('removing a line animates it out before it leaves the cart', async () => {
  const app = mount({ storage: { 'vapora.cart': [{ product_id: 7, qty: 1, price: '320.00' }, { product_id: 9, qty: 2, price: '900.00' }] } })
  try {
    await waitFor(() => byText(app.document, '.header-links button', 'Кошик'))
    byText(app.document, '.header-links button', 'Кошик').click()
    await waitFor(() => app.document.querySelector('.drawer [data-line="9"]'))
    app.document.querySelector('.drawer [data-line="9"] .link-btn').click()
    await waitFor(() => app.document.querySelector('.drawer [data-line="9"].leaving'))
    assert.equal(JSON.parse(app.window.localStorage.getItem('vapora.cart')).length, 2, 'still in the cart while it animates')
    await waitFor(() => !app.document.querySelector('.drawer [data-line="9"]'))
    assert.deepEqual(JSON.parse(app.window.localStorage.getItem('vapora.cart')).map((l) => l.product_id), [7])
  } finally { app.close() }
})

test('reduced motion: no flying copy, no exit delay, removal is immediate', async () => {
  const flights = []
  const app = mount({ setup: (w) => { withAnimations(flights)(w); reduced(w) } })
  try {
    await waitFor(() => byText(app.document, 'article.product', 'Ягоди'))
    byText(app.document, 'article.product', 'Ягоди').querySelector('.btn.primary').click()
    await waitFor(() => app.document.querySelector('.drawer'))
    await new Promise((r) => setTimeout(r, 400))
    assert.equal(app.document.querySelector('.fly'), null)
    assert.equal(flights.length, 0)
    app.document.querySelector('.drawer [data-line="7"] .link-btn').click()
    await waitFor(() => JSON.parse(app.window.localStorage.getItem('vapora.cart')).length === 0)
  } finally { app.close() }
})

test('each page change mounts a fresh <main> with the entrance animation', async () => {
  const app = mount()
  try {
    await waitFor(() => app.document.querySelector('article.product'))
    const first = app.document.querySelector('main#main')
    assert.ok(first.classList.contains('page-in'))
    byText(app.document, '.main-nav a', 'Каталог').click()
    await waitFor(() => app.document.querySelector('main#main') !== first)
    assert.ok(app.document.querySelector('main#main').classList.contains('page-in'))
  } finally { app.close() }
})
