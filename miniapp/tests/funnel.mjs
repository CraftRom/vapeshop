import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

// Воронка Mini App: ті самі кроки, що й на сайті, канал miniapp, лише назви полів без вмісту.
const session = new Map()
const sent = []
globalThis.window = { sessionStorage: { getItem: (k) => session.get(k) ?? null, setItem: (k, v) => session.set(k, v) } }
Object.defineProperty(globalThis, 'navigator', { value: { sendBeacon: (url, blob) => { sent.push({ url, blob }); return true } }, configurable: true })
const { track, trackFieldErrors } = await import('../src/funnel.js')
const bodies = async () => Promise.all(sent.map(async (s) => JSON.parse(await s.blob.text())))

assert.equal(track('visit', 'Google Ads!'), true)
assert.equal(track('visit'), false, 'крок — раз на вкладку')
assert.equal(track('refund'), false)
track('begin_checkout')
assert.deepEqual(trackFieldErrors(['contact_phone', 'street', 'comment']), [true, true])
assert.deepEqual(trackFieldErrors(['contact_phone']), [false])
const all = await bodies()
assert.ok(sent.every((s) => s.url === '/api/public/funnel'))
assert.deepEqual(all.map((b) => [b.step, b.field || b.source]), [['visit', 'googleads'], ['begin_checkout', ''], ['field_error', 'phone'], ['field_error', 'street']])
assert.ok(all.every((b) => b.channel === 'miniapp' && /^[A-Za-z0-9_-]{16,64}$/.test(b.visitor)))
assert.equal(new Set(all.map((b) => b.visitor)).size, 1)
// Telegram id і вміст полів ніколи не потрапляють у подію.
assert.ok(all.every((b) => Object.keys(b).every((k) => ['step', 'source', 'field', 'channel', 'visitor'].includes(k))))

// «Не відстежувати» — нічого не надсилається.
navigator.globalPrivacyControl = true
session.clear(); sent.length = 0
assert.equal(track('visit'), false)
assert.equal(sent.length, 0)

// Кроки підключені там, де вони стаються.
const src = (path) => readFileSync(new URL(`../src/${path}`, import.meta.url), 'utf8')
const app = src('App.jsx'), product = src('screens/ProductPage.jsx'), checkout = src('screens/Checkout.jsx')
assert.match(app, /track\('visit', acquisition\(\)\.source\)/)
assert.match(app, /if \(delta > 0 && !opts\.clear && !opts\.remove\) track\('add_to_cart'\)/)
assert.match(app, /setCompletedOrder\(order\)\s*\n\s*track\('purchase'\)/)
assert.match(product, /useEffect\(\(\) => \{ track\('view_item'\) \}, \[product\.id\]\)/)
assert.match(checkout, /useEffect\(\(\) => \{ track\('begin_checkout'\) \}, \[\]\)/)
assert.match(checkout, /trackFieldErrors\(\[\.\.\.missing\.map/)
assert.match(checkout, /trackFieldErrors\(\['contact_phone'\]\)/)
console.log('MINIAPP FUNNEL: 15/15')
