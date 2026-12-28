import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { mount, waitFor } from './helpers.mjs'

const css = readFileSync(new URL('../src/styles.css', import.meta.url), 'utf8')

test('logo accessible name starts with the visible text (WCAG 2.5.3)', async () => {
  const app = mount()
  try {
    await waitFor(() => app.document.querySelector('.logo'))
    const logo = app.document.querySelector('.logo')
    assert.equal(logo.getAttribute('aria-label'), null, 'the name comes from the visible text')
    assert.equal(logo.textContent.replace(/\s+/g, ' ').trim(), 'Vaporka 18+ — на головну')
  } finally { app.close() }
})

test('empty cart is a page with its own h1', async () => {
  const app = mount({ path: '/cart' })
  try {
    await waitFor(() => app.document.querySelector('.page-empty'))
    assert.equal(app.document.querySelectorAll('h1').length, 1)
    assert.match(app.document.querySelector('h1').textContent, /Кошик порожній/)
  } finally { app.close() }
})

test('product skeleton already holds the breadcrumbs, so the page does not jump when data arrives', async () => {
  let release
  const gate = new Promise((resolve) => { release = resolve })
  const app = mount({ path: '/product/7-ridyna', routes: async (url) => { if (/^\/api\/public\/products\/\d+$/.test(url.pathname)) await gate; return null } })
  try {
    await waitFor(() => app.document.querySelector('.product-page .sk'))
    const before = app.document.querySelector('.crumbs')
    assert.ok(before, 'crumbs are rendered with the skeleton')
    release()
    await waitFor(() => app.document.querySelector('#product-title'))
    assert.ok(app.document.querySelector('.crumbs'))
  } finally { release(); app.close() }
})

test('layout guards against shifts: crumbs stay one line, main reserves the viewport', () => {
  assert.match(css, /\.crumbs ol \{[^}]*flex-wrap: nowrap/)
  assert.match(css, /\.crumbs li:last-child \{[^}]*text-overflow: ellipsis/)
  assert.match(css, /main\.wrap \{[^}]*min-height: 100vh/)
})
