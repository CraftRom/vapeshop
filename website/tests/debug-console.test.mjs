// Консоль Eruda для тестування на телефонах: окремий файл поза першим екраном.
import test from 'node:test'
import assert from 'node:assert/strict'
import { existsSync, readFileSync, readdirSync } from 'node:fs'

const dist = new URL('../dist/', import.meta.url)
const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8')

test('eruda ships as dist/debug/eruda.js, not in /assets and not in index.html', () => {
  assert.ok(existsSync(new URL('debug/eruda.js', dist)))
  assert.ok(!readdirSync(new URL('assets/', dist)).some((n) => n.includes('eruda')))
  assert.doesNotMatch(readFileSync(new URL('index.html', dist), 'utf8'), /eruda/)
  assert.doesNotMatch(readFileSync(new URL('debug/eruda.js', dist), 'utf8'), /\/\/# sourceMappingURL=eruda\.js\.map/)
})

test('the site opens the console only when the panel allows it', () => {
  assert.match(read('../src/main.jsx'), /startDebugConsole\(config\?\.debug_console\)/)
  assert.match(read('../../backend/api/routers/site.py'), /"debug_console": bool\(shop\.debug_console_enabled\)/)
})

test('loader: panel switch, ?eruda=1, ?eruda=0, one script', async () => {
  const store = new Map()
  const added = []
  globalThis.window = { location: { search: '' }, sessionStorage: {
    getItem: (k) => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, v), removeItem: (k) => store.delete(k) } }
  globalThis.document = { createElement: () => ({}), head: { appendChild: (el) => added.push(el) } }
  const { startDebugConsole, debugConsoleRequested } = await import('../src/debugConsole.js')
  assert.equal(startDebugConsole(false, { search: '?eruda=1' }), false)
  assert.equal(startDebugConsole(true, { search: '' }), false)
  assert.equal(added.length, 0)
  assert.equal(startDebugConsole(true, { search: '?eruda=1' }), true)
  assert.equal(startDebugConsole(true, { search: '' }), true)
  assert.deepEqual(added.map((s) => s.src), ['/debug/eruda.js'])
  assert.equal(debugConsoleRequested('?eruda=0'), false)
  assert.equal(debugConsoleRequested(''), false)
})
