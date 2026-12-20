// Бюджет першого завантаження сайту (gzip). Зростання понад межу має бути свідомим рішенням.
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { gzipSync } from 'node:zlib'

const assets = new URL('../dist/assets/', import.meta.url)
const files = readdirSync(assets)
const html = readFileSync(new URL('../dist/index.html', import.meta.url), 'utf8')
const gzip = (name) => gzipSync(readFileSync(new URL(name, assets))).length
const kb = (bytes) => `${(bytes / 1024).toFixed(1)} kB`
// Перший екран: вхідний скрипт і те, що він тягне статично (modulepreload). Решта — за потреби.
// CSS: перший екран — лише таблиця стилів з index.html; відгуки й кошик мають власні, що вантажаться з шматком.
const BUDGET = { firstJs: 75 * 1024, allJs: 130 * 1024, firstCss: 9 * 1024, allCss: 11 * 1024 }
const firstView = [...html.matchAll(/<(?:script[^>]+src|link[^>]+rel="modulepreload"[^>]+href)="\/assets\/([^"]+\.js)"/g)].map((m) => m[1])

test('first view downloads one entry script and one stylesheet', () => {
  assert.equal((html.match(/<script[^>]+src=/g) || []).length, 1)
  assert.equal((html.match(/<link[^>]+rel="stylesheet"/g) || []).length, 1)
  assert.match(html, /<html lang="uk">/)
})

test('checkout, account, blog, reviews and the markdown parser are separate chunks, not in the first view', () => {
  for (const name of ['cart-', 'account-', 'content-', 'react-markdown-', 'growth-']) {
    assert.ok(files.some((n) => n.startsWith(name) && n.endsWith('.js')), `no ${name}*.js chunk`)
    assert.ok(!firstView.some((n) => n.startsWith(name)), `${name} is preloaded on the first view`)
  }
})

test('JavaScript and CSS stay within the gzip budget', () => {
  const first = firstView.reduce((s, n) => s + gzip(n), 0)
  const all = files.filter((n) => n.endsWith('.js')).reduce((s, n) => s + gzip(n), 0)
  const css = files.filter((n) => n.endsWith('.css')).reduce((s, n) => s + gzip(n), 0)
  const firstCss = [...html.matchAll(/<link[^>]+rel="stylesheet"[^>]+href="\/assets\/([^"]+\.css)"/g)].reduce((s, m) => s + gzip(m[1]), 0)
  assert.ok(first <= BUDGET.firstJs, `first view JS ${kb(first)} > ${kb(BUDGET.firstJs)}`)
  assert.ok(all <= BUDGET.allJs, `all JS ${kb(all)} > ${kb(BUDGET.allJs)}`)
  assert.ok(firstCss > 0 && firstCss <= BUDGET.firstCss, `first view CSS ${kb(firstCss)} > ${kb(BUDGET.firstCss)}`)
  assert.ok(css <= BUDGET.allCss, `all CSS ${kb(css)} > ${kb(BUDGET.allCss)}`)
})
