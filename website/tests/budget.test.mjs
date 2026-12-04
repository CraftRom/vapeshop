// Бюджет першого завантаження сайту (gzip). Зростання понад межу має бути свідомим рішенням.
import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync, readdirSync } from 'node:fs'
import { gzipSync } from 'node:zlib'

const assets = new URL('../dist/assets/', import.meta.url)
const files = readdirSync(assets)
const gzip = (name) => gzipSync(readFileSync(new URL(name, assets))).length
const BUDGET = { js: 120 * 1024, css: 8 * 1024 }

test('first view downloads one script and one stylesheet', () => {
  const html = readFileSync(new URL('../dist/index.html', import.meta.url), 'utf8')
  assert.equal((html.match(/<script[^>]+src=/g) || []).length, 1)
  assert.equal((html.match(/<link[^>]+rel="stylesheet"/g) || []).length, 1)
  assert.match(html, /<html lang="uk">/)
})

test('JavaScript and CSS stay within the gzip budget', () => {
  const js = files.filter((n) => n.endsWith('.js')).reduce((s, n) => s + gzip(n), 0)
  const css = files.filter((n) => n.endsWith('.css')).reduce((s, n) => s + gzip(n), 0)
  assert.ok(js <= BUDGET.js, `JS ${(js / 1024).toFixed(1)} kB > ${BUDGET.js / 1024} kB`)
  assert.ok(css <= BUDGET.css, `CSS ${(css / 1024).toFixed(1)} kB > ${BUDGET.css / 1024} kB`)
})
