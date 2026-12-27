// Оформлення в Mini App на різних «пристроях» і версіях Telegram.
//
// Привід: покупниця на iPhone не могла оформити замовлення. З #88 у Telegram
// форма не мала власної кнопки «Підтвердити» — лише нативну кнопку Telegram,
// яку частина клієнтів не малює. Тепер кнопка у формі є завжди, і цей набір
// стереже, що на кожному екрані до неї можна дійти й натиснути її.
//
// Використовується СПРАВЖНІЙ SDK telegram-web-app.js (TELEGRAM_SDK, з
// @twa-dev/sdk або telegram.org): на старих версіях він сам кидає
// WebAppMethodUnsupported, тож тест ловить виклики, які старий клієнт не
// підтримує. Події до «клієнта» (TelegramWebviewProxy, як на iOS/Android)
// записуються, тож видно, що Mini App просила показати нативну кнопку.
//
// Обмеження: це Chromium з розмірами й параметрами пристроїв, не WebKit і не
// справжній Telegram. Ручна перевірка на телефонах — docs/QA_DEVICES_UA.md.
import assert from 'node:assert/strict'
import { readFileSync, mkdirSync } from 'node:fs'
import { chromium } from 'playwright'
import { pageFixture } from './paged-fixture.mjs'

// Офіційний скрипт Telegram, як його вантажить index.html; копія — у пакеті @twa-dev/sdk.
const SDK = process.env.TELEGRAM_SDK || new URL('./node_modules/@twa-dev/sdk/src/telegram-web-apps.js', import.meta.url).pathname
const sdkSource = readFileSync(SDK, 'utf8')
const BASE = (process.env.MINIAPP_URL || 'http://127.0.0.1:5174') + '/app/'
const OUT = process.env.QA_OUTPUT_DIR || 'qa/output'
mkdirSync(OUT, { recursive: true })

const DARK = { bg_color: '#18222d', text_color: '#ffffff', hint_color: '#b1c3d5', link_color: '#62bcf9', button_color: '#2ea6ff', button_text_color: '#ffffff', secondary_bg_color: '#131415' }
const LIGHT = { bg_color: '#ffffff', text_color: '#000000', hint_color: '#999999', link_color: '#2481cc', button_color: '#2481cc', button_text_color: '#ffffff', secondary_bg_color: '#efeff3' }

// name, viewport, Bot API версія клієнта, платформа, тема, режим
const DEVICES = [
  { name: 'iPhone SE (1) · Telegram 6.0', width: 320, height: 568, version: '6.0', platform: 'ios', theme: LIGHT },
  { name: 'iPhone 8 · 6.9 · темна', width: 375, height: 667, version: '6.9', platform: 'ios', theme: DARK },
  { name: 'iPhone X · 7.0 · половина екрана', width: 375, height: 420, version: '7.0', platform: 'ios', theme: DARK },
  { name: 'iPhone 12 · 7.10 · темна · сніг', width: 390, height: 844, version: '7.10', platform: 'ios', theme: DARK, festive: true },
  { name: 'iPhone 15 Pro Max · 8.0 · на весь екран', width: 430, height: 932, version: '8.0', platform: 'ios', theme: DARK, fullscreen: true, festive: true },
  { name: 'Android 360 · 7.0', width: 360, height: 640, version: '7.0', platform: 'android', theme: LIGHT },
  { name: 'Android 412 · 8.0 · темна · сніг', width: 412, height: 915, version: '8.0', platform: 'android', theme: DARK, festive: true },
  { name: 'Telegram Desktop · 8.0', width: 384, height: 694, version: '8.0', platform: 'tdesktop', theme: LIGHT, desktop: true },
  { name: 'Telegram macOS · 7.10 · темна', width: 400, height: 640, version: '7.10', platform: 'macos', theme: DARK, desktop: true },
  { name: 'web.telegram.org · 7.2', width: 390, height: 700, version: '7.2', platform: 'weba', theme: LIGHT, web: true },
]

let checks = 0
const check = (condition, label) => { assert.ok(condition, label); checks++; console.log(`PASS ${label}`) }
const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH, args: ['--no-sandbox'] } : {}) })

async function run(device) {
  const mobile = !device.desktop && !device.web
  const context = await browser.newContext({ viewport: { width: device.width, height: device.height }, isMobile: mobile, hasTouch: mobile,
    colorScheme: device.theme === DARK ? 'dark' : 'light' })
  const page = await context.newPage()
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  page.on('console', (message) => {
    // SDK пише console.error саме тоді, коли метод не підтримується версією клієнта.
    if (message.type() === 'error' && message.text().includes('[Telegram.WebApp]')) errors.push(message.text())
  })
  const state = { checkout: [] }
  await page.addInitScript(({ proxy }) => {
    window.__tgEvents = []
    if (proxy) window.TelegramWebviewProxy = { postEvent(type, data) { window.__tgEvents.push([type, data ? JSON.parse(data) : null]) } }
  }, { proxy: !device.web })
  await page.route('https://telegram.org/**', (route) => route.fulfill({ body: sdkSource, contentType: 'text/javascript' }))
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    const method = route.request().method()
    let data = []
    if (path.endsWith('/config')) data = { novaposhta_enabled: false, age_confirmed: true, currency: 'грн', festive: Boolean(device.festive), bonus_enabled: false, volume_discount_enabled: false, referral_enabled: false }
    else if (path.endsWith('/checkout/quote')) data = { subtotal: '2970.00', discount: '0.00', discount_source: '', bonus_available: '0.00', bonus_used: '0.00', total: '2970.00', quote_token: 'a'.repeat(64) }
    else if (path.endsWith('/checkout') && method === 'POST') { state.checkout.push(route.request().postDataJSON()); data = { order_id: 77, total: '2970.00', payment_method: 'cod' } }
    else if (path.endsWith('/cart')) data = { lines: [1, 2, 3].map((id) => ({ product_id: id, name: `Elf Bar GH23000 смак ${id} з довгою назвою`, qty: 1, price: '990.00', stock: 10, line_total: '990.00' })), subtotal: '2970.00' }
    else if (path.endsWith('/profile')) data = { first_name: 'Олена', phone: '+380671234567', bonus_balance: '0.00', max_bonus_now: '0.00', orders_count: 0 }
    else if (path.endsWith('/categories')) data = [{ id: 1, name: 'Товари' }]
    else if (path.endsWith('/products')) data = [{ id: 1, category_id: 1, name: 'Товар', price: '990.00', stock: 10 }]
    await route.fulfill({ json: pageFixture(route, data) })
  })
  const hash = new URLSearchParams({
    tgWebAppData: 'user=%7B%22id%22%3A123%2C%22first_name%22%3A%22QA%22%7D&auth_date=1700000000&hash=' + 'f'.repeat(64),
    tgWebAppVersion: device.version, tgWebAppPlatform: device.platform, tgWebAppThemeParams: JSON.stringify(device.theme),
    ...(device.fullscreen ? { tgWebAppFullscreen: '1' } : {}),
  })
  await page.goto(BASE + '#' + hash.toString())
  if (device.fullscreen) {
    // Повноекранний режим iPhone: «чубчик» зверху й смужка жесту знизу.
    await page.evaluate(() => {
      window.Telegram.WebView.receiveEvent('safe_area_changed', { top: 59, bottom: 34, left: 0, right: 0 })
      window.Telegram.WebView.receiveEvent('content_safe_area_changed', { top: 46, bottom: 0, left: 0, right: 0 })
    })
  }
  const label = (text) => `${device.name}: ${text}`
  await page.getByRole('button', { name: 'Оформити', exact: true }).click()
  await page.getByRole('heading', { name: 'Оформлення', exact: true }).waitFor()
  await page.locator('#surname').fill('Коваль')
  await page.locator('#city').fill('Київ')
  await page.locator('#address').fill('Відділення 1')
  await page.locator('.summary .total').getByText('2 970,00 грн', { exact: true }).waitFor()

  const button = page.locator('.checkout-submit button')
  check(await button.count() === 1, label('кнопка «Підтвердити замовлення» є у формі'))
  await button.scrollIntoViewIfNeeded()
  // Перевіряємо і після відкладеної прокрутки поля при появі клавіатури.
  await page.waitForTimeout(500)
  const box = await button.boundingBox()
  const viewport = page.viewportSize()
  check(box && box.y >= 0 && box.y + box.height <= viewport.height + 1, label('кнопку можна прокрутити в межі екрана'))
  check(box.height >= 40 && box.width >= Math.min(200, viewport.width - 40), label(`кнопка достатньо велика для пальця (${Math.round(box.width)}×${Math.round(box.height)})`))
  // Справжній клік у центр: якщо кнопку щось перекриває (нижня панель, сніг,
  // безпечна зона), клік дістанеться тому, що зверху, і замовлення не піде.
  const top = await page.evaluate(({ x, y }) => {
    const hit = document.elementFromPoint(x, y)
    return hit ? hit.closest('.checkout-submit button') !== null || hit.outerHTML.slice(0, 120) : 'nothing'
  }, { x: box.x + box.width / 2, y: box.y + box.height / 2 })
  check(top === true, label(`кнопку нічого не перекриває (${top === true ? 'ok' : top})`))
  if (!device.web) {
    const shown = await page.evaluate(() => window.__tgEvents.filter(([type]) => type === 'web_app_setup_main_button').at(-1)?.[1])
    check(shown?.is_visible && /^Підтвердити/.test(shown.text || ''), label('Mini App також просить Telegram показати свою кнопку з сумою'))
  }
  // Низ форми з кнопкою — те, що бачить покупець перед підтвердженням.
  await page.screenshot({ path: `${OUT}/devices-${device.platform}-${device.width}x${device.height}.png` })
  await page.mouse.click(box.x + box.width / 2, box.y + box.height / 2)
  await page.getByRole('heading', { name: 'Замовлення №77 прийнято', exact: true }).waitFor({ timeout: 8000 })
  check(state.checkout.length === 1, label('замовлення відправлено рівно один раз'))
  check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), label('без горизонтальної прокрутки'))
  check(errors.length === 0, label(`без помилок JS і непідтримуваних методів SDK${errors.length ? ': ' + errors.join(' | ') : ''}`))
  await context.close()
}

try {
  for (const device of DEVICES) await run(device)
  console.log(`MINIAPP DEVICES: ${checks}/${checks}`)
} finally {
  await browser.close()
}
