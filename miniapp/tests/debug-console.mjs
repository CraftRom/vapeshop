/** Консоль Eruda (src/debugConsole.js) для ручного тестування на телефонах.
 *
 * Покупець її не бачить: файл вантажиться лише коли в панелі увімкнено
 * «Консоль налагодження» І тестувальник відкрив Mini App з startapp=eruda
 * (або ?eruda=1). Вимкнули в панелі — консоль не відкривається навіть у
 * вкладці, де її раніше просили.
 */
import { readFileSync } from 'node:fs'

let bad = 0
const ok = (cond, label) => {
  if (cond) console.log(`  ✓ ${label}`)
  else { bad += 1; console.log(`  ✗ ${label}`) }
}

const store = new Map()
const added = []
globalThis.window = {
  location: { search: '' },
  sessionStorage: {
    getItem: (k) => (store.has(k) ? store.get(k) : null),
    setItem: (k, v) => store.set(k, String(v)),
    removeItem: (k) => store.delete(k),
  },
}
globalThis.document = {
  createElement: () => ({}),
  head: { appendChild: (el) => added.push(el) },
}
const { debugConsoleRequested, startDebugConsole } = await import('../src/debugConsole.js')

ok(!startDebugConsole(false, { search: '?eruda=1', base: '/app/' }) && added.length === 0, 'вимкнено в панелі: ?eruda=1 нічого не вантажить')
ok(!startDebugConsole(true, { search: '', base: '/app/' }) && added.length === 0, 'увімкнено, але не попросили: нічого не вантажиться')
ok(startDebugConsole(true, { startParam: 'eruda', search: '', base: '/app/' }) && added.length === 1, 'startapp=eruda відкриває консоль')
ok(added[0]?.src === '/app/debug/eruda.js', 'файл береться з власного домену (CSP script-src self), не з CDN')
ok(startDebugConsole(true, { search: '' }) && added.length === 1, 'повторний виклик не додає другий скрипт')
ok(debugConsoleRequested('', ''), 'прохання пам\'ятається до кінця вкладки')
ok(!debugConsoleRequested('?eruda=0', '') && !debugConsoleRequested('', ''), '?eruda=0 знімає прохання')
debugConsoleRequested('?eruda=1', '')
startDebugConsole(false, { search: '' })
ok(!debugConsoleRequested('', ''), 'вимкнення в панелі стирає збережене прохання')

const app = readFileSync('src/App.jsx', 'utf8')
const vite = readFileSync('vite.config.js', 'utf8')
const backend = readFileSync('../backend/api/routers/shop.py', 'utf8')
ok(/startDebugConsole\(value\?\.debug_console/.test(app), 'App передає прапорець із /config')
ok(/debug_console=bool\(shop\.debug_console_enabled\)/.test(backend), 'сервер віддає debug_console у /config')
ok(/fileName: 'debug\/eruda\.js'/.test(vite) && /debugConsolePlugin\(\)/.test(vite), 'збірка кладе eruda.js у debug/, поза бюджет /assets')

if (bad) { console.log(`✗ debug-console: ${bad}`); process.exit(1) }
console.log('✓ debug-console')
