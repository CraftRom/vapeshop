import test from 'node:test'
import assert from 'node:assert/strict'
import { config, mount, response, waitFor } from './helpers.mjs'

const festive = (value) => (url) => url.pathname === '/api/public/site-config' ? response({ ...config, festive: value }) : null

test('festive season shows decorative snow that screen readers skip', async () => {
  const app = mount({ routes: festive(true) })
  try {
    await waitFor(() => app.document.querySelector('.snow') && app.document.documentElement.classList.contains('festive'), 'snow did not appear')
    const snow = app.document.querySelector('.snow')
    assert.equal(snow.getAttribute('aria-hidden'), 'true')
    assert.ok(snow.querySelectorAll('i').length >= 18)
    assert.match(snow.querySelector('i').getAttribute('style'), /--duration: [\d.]+s/)
    assert.ok(app.document.documentElement.classList.contains('festive'), 'шапки снігу й кульки на кнопках')
  } finally { app.close() }
})

test('no snow outside the season', async () => {
  const app = mount({ routes: festive(false) })
  try {
    await waitFor(() => app.document.querySelector('article.product'))
    assert.equal(app.document.querySelector('.snow'), null)
    assert.ok(!app.document.documentElement.classList.contains('festive'))
  } finally { app.close() }
})

test('visitors who asked for less motion get no falling snow, only the static decorations', async () => {
  const setup = (window) => {
    window.matchMedia = (query) => ({ matches: query.includes('reduce'), media: query, addEventListener() {}, removeEventListener() {} })
  }
  const app = mount({ routes: festive(true), setup })
  try {
    await waitFor(() => app.document.querySelector('article.product') && app.document.documentElement.classList.contains('festive'))
    assert.equal(app.document.querySelector('.snow'), null)
  } finally { app.close() }
})
