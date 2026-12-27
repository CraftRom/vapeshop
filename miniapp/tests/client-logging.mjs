import assert from 'node:assert/strict'
import fs from 'node:fs'

const logger = fs.readFileSync('src/logger.js', 'utf8')
const api = fs.readFileSync('src/api.js', 'utf8')
const app = fs.readFileSync('src/App.jsx', 'utf8')
const tg = fs.readFileSync('src/telegram.js', 'utf8')
const photo = fs.readFileSync('src/photo.jsx', 'utf8')
const version = fs.readFileSync('src/version.js', 'utf8')
let failed = 0
function check(ok, name) { console.log(`  ${ok ? '✓' : '✗'} ${name}`); if (!ok) failed++ }

// Тут стояла перевірка точного номера 2.11.0: на 2.12.0 вона впала, а
// зведення цього не побачило (друкувалось FAIL, а воно шукає ✗). Номер
// версії журналу вітрини не стосується — перевіряємо лише, що він є.
check(/APP_VERSION = '\d+\.\d+\.\d+'/.test(version), 'версія вітрини задана')
check(logger.includes("/api/shop/client-log"), 'є endpoint клієнтського журналу')
check(logger.includes('MAX_PER_SESSION'), 'є межа записів на сесію')
check(!logger.includes('init_data: init,'), 'raw initData не відправляється')
check(logger.includes('unhandledrejection') && logger.includes("window.addEventListener('error'"), 'глобальні JS помилки логуються')
check(api.includes('AbortController') && api.includes('12000'), 'API має мережевий timeout')
check(api.includes('storefront.api.network_error') && api.includes('storefront.api.http_error'), 'мережеві та HTTP помилки розділені')
check(api.includes("AUTH_FAILURE_EVENT = 'elfar:auth-failure'") && api.includes('signalAuthFailure(detail)'), '401 Mini App є термінальною подією, а не reconnect-loop')
check(app.includes("err?.authFailure || err?.status === 401"), 'realtime не перепідключається після втрати авторизації')
check(app.includes("!document.hidden && navigator.onLine !== false"), 'очікуваний disconnect прихованого WebView не засмічує warning-журнал')
check(app.includes('waitForInitData(2500)'), 'Telegram initData чекаємо перед fatal')
check(app.includes('storefront.telegram.initdata_missing'), 'відсутність initData потрапляє в журнал')
check(tg.includes('isTelegramContext()'), 'контекст Telegram визначається динамічно')
check(logger.includes('safePath('), 'битий filename у window.error не валить сам logger')
check(photo.includes('!product.has_photo'), 'товари без фото не роблять зайвий GET → 404')
check(photo.includes('storefront.photo.failed'), 'реальні збої фото потрапляють у журнал')
check(/LIMITS = \{ 'detail-image': 1600/.test(photo) && photo.includes('LIMITS[className] || 960'), 'картки не просять 1600 px копій (iOS відкидав фото пачками)')
{
  const MEDIA = new RegExp(photo.match(/const MEDIA = \/(.+)\/i/)[1], 'i')
  check(MEDIA.test('/media/products/elf-bar-0123456789ab.jpg') && MEDIA.test('/media/old-0123456789ab.jpg'),
    'фото з папок сховища (/media/products/…) і старі з кореня отримують WebP-копії')
  check(!MEDIA.test('/media/../x.jpg') && !MEDIA.test('/media/unknown/x.jpg'), 'чужі шляхи /media/ не переписуються')
}
check(photo.includes('setAttempt(1)') && photo.includes('retrySource(src)'), 'перша помилка фото — повторна спроба меншою копією, а не порожня картка')
check(/render_failed[\s\S]{0,400}src: logSource/.test(photo), 'render_failed пише адресу фото, яке не відкрилося')


check(tg.includes('legacyHostRedirectUrl') && tg.includes("['www.elfar.pp.ua', 'elfar.pp.ua']"), 'www self-heal зберігає поточний URL')
check(tg.includes("BRIDGE_PARAM = 'elfarInitData'") && tg.includes('stripBridgeFromUrl'), 'legacy host переносить підпис fragment-bridge і прибирає його з URL')
check(tg.includes('CACHE_TTL_MS = 15 * 60 * 1000') && tg.includes('sameUser'), 'fallback-кеш короткий і перевіряє Telegram user id коли він доступний')
check(tg.includes('fromSearch()') && tg.includes("return fromParamString(window.location.search)"), 'initData читається також із query')
check(app.includes('storefront.telegram.initdata_recovered'), 'відновлення initData з кешу логуються')

check(fs.readFileSync('src/main.jsx', 'utf8').includes('waitForInitData(4000)'), 'legacy www чекає initData перед redirect')
check(fs.readFileSync('src/main.jsx', 'utf8').includes('authBridged: Boolean(initData)'), 'legacy redirect логують із результатом bridge')

console.log(`\nЖУРНАЛ ВІТРИНИ: ${failed ? `ПРОВАЛЕНО: ${failed}` : 'усе витримано'}`)
if (failed) process.exit(1)

// Виконуємо ті самі функції, що готують src та srcset у WebView.
const calls = []
const images = new Function('api', `
  ${photo.slice(photo.indexOf('const WIDTHS'), photo.indexOf('function logSource')).replaceAll('export ', '')}
  return { responsive, retrySource, freshPhoto }
`)({ product: async (id) => {
  calls.push(id)
  return { id: 42, photo_url: '/media/products/current.webp' }
} })
const oldURL = '/media/old-0123456789ab.webp'
const newURL = await images.freshPhoto(oldURL, 42)
assert.equal(newURL, '/media/products/current.webp')
assert.equal(await images.freshPhoto(newURL, 42), newURL)
assert.equal(await images.freshPhoto(oldURL, 41), oldURL)
assert.deepEqual(calls, [42, 41])
assert.equal(images.retrySource(newURL, 320), '/api/public/media/products/current.webp?w=320&retry=1')
assert.doesNotMatch(images.responsive(newURL, 'store-card-image').srcSet, /960w|1600w/)
assert.match(images.responsive(newURL, 'detail-image').srcSet, /1600w/)

// Run the actual connection handler with deterministic lifecycle events.
const connectBody = app.split('const connect = async () => {')[1].split('const wake =')[0]
const simulate = new Function('document', 'navigator', 'active', 'cancelled', 'status', `
  let stopped = false, controller = null, retryAt = 0, retryMs = 1000
  let warnings = 0, reconnects = 0
  const stopConnection = () => {}
  const onOrder = () => {}
  const isMiniAppActive = () => active.value
  const clientLog = () => { warnings++ }
  const scheduleReconnect = () => { reconnects++ }
  const consumeOrderEvents = async () => {
    if (cancelled) controller.abort()
    document.hidden = document.after
    navigator.onLine = navigator.after
    active.value = active.after
    throw Object.assign(new Error('disconnect'), { status })
  }
  const connect = async () => {${connectBody}
  return connect().then(() => ({ warnings, reconnects, retryAt }))
`)
const disconnect = (hidden, online, active, cancelled = false, status = 503) =>
  simulate({ hidden: false, after: hidden }, { onLine: true, after: online }, { value: true, after: active }, cancelled, status)
assert.equal((await disconnect(false, true, true)).warnings, 1)
assert.equal((await disconnect(true, true, true)).warnings, 0)
assert.equal((await disconnect(false, false, true)).warnings, 0)
assert.equal((await disconnect(false, true, false)).warnings, 0)
assert.deepEqual(await disconnect(false, true, true, true), { warnings: 0, reconnects: 0, retryAt: 0 })
assert.deepEqual(await disconnect(false, true, true, false, 401), { warnings: 0, reconnects: 0, retryAt: 0 })
