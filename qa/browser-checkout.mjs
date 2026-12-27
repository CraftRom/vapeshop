import { pageFixture } from './paged-fixture.mjs'
import assert from 'node:assert/strict'
import { chromium } from 'playwright'

const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH, args: ['--no-sandbox'] } : {}) })
let checks = 0
const check = (condition, label) => { assert.ok(condition, label); checks++; console.log(`PASS ${label}`) }
const tokens = ['a'.repeat(64), 'b'.repeat(64), 'c'.repeat(64)]

async function setup(width = 390, directory = false, hasTouch = false, nativeButton = false, defaultPayment = undefined) {
  const context = await browser.newContext({ hasTouch, viewport: { width, height: 820 } })
  const page = await context.newPage()
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  const state = { quoteFail: false, checkoutMode: 'success', checkoutCalls: [], quoteCalls: [], updated: false, committed: false, slowOld: false, delays: false, alert: '' }
  await page.addInitScript((native) => {
    // Нативна кнопка Telegram: запамʼятовуємо текст, стан і обробник, щоб «натиснути» її з тесту.
    const MainButton = native ? { text: '', visible: false, progress: false, active: true, handlers: [],
      setText(t) { this.text = t }, show() { this.visible = true }, hide() { this.visible = false },
      showProgress() { this.progress = true }, hideProgress() { this.progress = false },
      enable() { this.active = true }, disable() { this.active = false },
      onClick(f) { this.handlers.push(f) }, offClick(f) { this.handlers = this.handlers.filter((h) => h !== f) } } : undefined
    window.__haptics = []
    const HapticFeedback = native ? { impactOccurred(s) { window.__haptics.push(s) }, notificationOccurred(s) { window.__haptics.push(s) } } : undefined
    window.Telegram = { WebApp: { MainButton, HapticFeedback, initData: 'user=%7B%22id%22%3A123%7D&auth_date=1&hash=test', platform: 'tdesktop', initDataUnsafe: { user: { id: 123 } }, ready() {}, expand() {}, disableVerticalSwipes() {}, onEvent() {}, offEvent() {}, close() { window.__checkoutClosed = true }, showAlert(text, callback) { window.__checkoutAlert = text; callback?.() } } }
  }, nativeButton)
  await page.route('https://telegram.org/**', (route) => route.fulfill({ body: '' }))
  await page.route('**/api/**', async (route) => {
    const path = new URL(route.request().url()).pathname
    const method = route.request().method()
    let data = []
    if (path.endsWith('/config')) data = { ...(defaultPayment ? { default_payment_method: defaultPayment } : {}), novaposhta_enabled: directory, age_confirmed: true, currency: 'грн', bonus_enabled: true, bonus_max_percent: '30', volume_discount_enabled: true, volume_discount_min: '100', volume_discount_percent: '10', referral_enabled: false }
    else if (path.endsWith('/delivery/cities')) data = { items: [{ label: 'с. Зелене', settlement_ref: 's1', warehouses: 1 }] }
    else if (path.endsWith('/delivery/warehouses')) {
      state.directoryQuery = new URL(route.request().url()).searchParams
      data = { items: [{ ref: 'w1', city_ref: 'c1', label: 'Відділення №1' }] }
    }
    else if (path.endsWith('/checkout/quote')) {
      const body = route.request().postDataJSON()
      state.quoteCalls.push(body)
      if (state.quoteFail || state.committed) { await route.fulfill({ status: 400, json: { detail: state.committed ? 'Кошик порожній' : 'Не вдалося розрахувати суму' } }); return }
      const updated = state.updated
      data = body.promo_code === 'P20'
        ? { subtotal: '199.90', discount: '39.98', discount_source: 'promo', bonus_available: '47.98', bonus_used: body.use_bonus ? '47.98' : '0.00', total: body.use_bonus ? '111.94' : '159.92', quote_token: tokens[2] }
        : { subtotal: updated ? '209.90' : '199.90', discount: updated ? '20.99' : '19.99', discount_source: 'volume', bonus_available: '53.97', bonus_used: body.use_bonus ? '53.97' : '0.00', total: updated ? '188.91' : body.use_bonus ? '125.94' : '179.91', quote_token: updated ? tokens[1] : tokens[0] }
      if (state.delays) await new Promise((resolve) => setTimeout(resolve, body.use_bonus ? 30 : 650))
    } else if (path.endsWith('/checkout') && method === 'POST') {
      const payload = route.request().postDataJSON()
      state.checkoutCalls.push(payload)
      if (state.checkoutMode === 'changed' && state.checkoutCalls.length === 1) {
        state.updated = true
        await route.fulfill({ status: 409, json: { detail: 'Кошик або сума змінилися. Перевірте оновлений підсумок і підтвердьте ще раз' } }); return
      }
      if (state.checkoutMode === 'lost' && state.checkoutCalls.length === 1) {
        state.committed = true
        await route.abort('failed'); return
      }
      data = { order_id: 42, total: state.updated ? '188.91' : '179.91', payment_method: 'card' }
    } else if (path.endsWith('/promo/check')) data = { ok: true, discount: '39.98' }
    else if (path.endsWith('/cart')) data = { lines: [{ product_id: 1, name: 'Товар', qty: 1, price: '199.90', stock: 10, line_total: '199.90' }], subtotal: '199.90' }
    else if (path.endsWith('/profile')) data = { first_name: 'Дмитро', phone: '+380671234567', bonus_balance: '100.00', max_bonus_now: '59.97', orders_count: 0 }
    else if (path.endsWith('/categories')) data = [{ id: 1, name: 'Товари' }]
    else if (path.endsWith('/products')) data = [{ id: 1, category_id: 1, name: 'Товар', price: '199.90', stock: 10 }]
    await route.fulfill({ json: pageFixture(route, data) })
  })
  await page.goto((process.env.MINIAPP_URL || 'http://127.0.0.1:5174') + '/app/')
  await page.getByRole('button', { name: 'Оформити', exact: true }).click()
  await page.getByRole('heading', { name: 'Оформлення', exact: true }).waitFor()
  await page.locator('#surname').fill('Тест')
  if (directory) return { page, context, state, errors }
  await page.locator('#city').fill('Київ')
  await page.locator('#address').fill('Відділення 1')
  return { page, context, state, errors }
}

try {
  for (const width of [320, 390, 1280]) {
    const { page, context, state, errors } = await setup(width)
    await page.locator('.summary .total').getByText('179,91 грн', { exact: true }).waitFor()
    check(await page.locator('.summary').getByText('19,99 грн', { exact: false }).count() > 0, `${width}px автоматична знижка із сервера`)
    check((await page.getByText(/доступно/).innerText()).includes('53,97'), `${width}px бонусний ліміт після знижки`)
    await page.getByRole('checkbox').check()
    await page.locator('.summary .total').getByText('125,94 грн', { exact: true }).waitFor()
    check(state.quoteCalls.some((input) => input.use_bonus), `${width}px бонуси розраховує сервер`)
    await page.getByRole('checkbox').uncheck()
    await page.locator('.summary .total').getByText('179,91 грн', { exact: true }).waitFor()
    await page.getByRole('button', { name: 'Підтвердити замовлення', exact: true }).dblclick()
    await page.locator('.order-success').getByText('179,91 грн', { exact: true }).waitFor()
    check(state.checkoutCalls.length === 1 && state.checkoutCalls[0].quote_token === tokens[0], `${width}px double click надсилає один POST з показаним підсумком`)
    check((await page.locator('.order-success').innerText()).includes('179,91 грн'), `${width}px успіх з точною сумою`)
    check(await page.getByRole('heading', { name: 'Замовлення №42 прийнято', exact: true }).isVisible(), `${width}px результат має номер замовлення`)
    check(await page.getByRole('button', { name: 'Чат замовлення', exact: true }).isVisible(), `${width}px доступний перехід до чату`)
    await page.screenshot({ path: (process.env.QA_OUTPUT_DIR || 'qa/output') + `/success-stage6-${width}.png` })
    await page.waitForTimeout(500)
    check(!await page.evaluate(() => window.__checkoutClosed) && await page.locator('.order-success').isVisible(), `${width}px застосунок не закриває результат автоматично`)
    check(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `${width}px результат не виходить за межі екрана`)
    await page.getByRole('button', { name: 'Продовжити покупки', exact: true }).click()
    await page.locator('.store-card').first().waitFor()
    check(state.checkoutCalls.length === 1, `${width}px вихід з результату не повторює checkout`)
    check(!errors.length, `${width}px без помилок React`)
    await context.close()
  }
  {
    const { page, context, state } = await setup()
    await page.locator('.summary .total').getByText('179,91 грн', { exact: true }).waitFor()
    state.delays = true
    // Trigger two quotes, with the older response arriving last.
    await page.getByRole('checkbox').check()
    await page.getByRole('checkbox').uncheck()
    await page.getByRole('checkbox').check()
    await page.locator('.summary .total').getByText('125,94 грн', { exact: true }).waitFor()
    await page.waitForTimeout(750)
    check((await page.locator('.summary .total').innerText()).includes('125,94'), 'стара відповідь quote не перезаписує новий вибір бонусів')
    await page.locator('#promo').fill('P20')
    await page.getByRole('button', { name: 'Застосувати', exact: true }).click()
    await page.locator('.summary .total').getByText('111,94 грн', { exact: true }).waitFor()
    check((await page.locator('.summary').innerText()).includes('39,98'), 'перемагає промокод; бонуси перераховані після нього')
    await context.close()
  }
  {
    const { page, context, state } = await setup()
    await page.locator('.summary .total').getByText('179,91 грн', { exact: true }).waitFor()
    state.quoteFail = true
    await page.getByRole('checkbox').check()
    await page.getByRole('button', { name: 'Повторити розрахунок', exact: true }).waitFor()
    check(await page.getByRole('button', { name: 'Підтвердити замовлення', exact: true }).isDisabled(), 'збій quote показаний і не дозволяє оформлення за старою сумою')
    state.quoteFail = false
    await page.getByRole('button', { name: 'Повторити розрахунок', exact: true }).click()
    await page.locator('.summary .total').getByText('125,94 грн', { exact: true }).waitFor()
    check(await page.getByRole('button', { name: 'Підтвердити замовлення', exact: true }).isEnabled(), 'повтор quote відновлює оформлення')
    await context.close()
  }
  {
    const { page, context, state } = await setup()
    state.checkoutMode = 'changed'
    await page.getByRole('button', { name: 'Підтвердити замовлення', exact: true }).click()
    await page.locator('.summary .total').getByText('188,91 грн', { exact: true }).waitFor()
    check(state.checkoutCalls.length === 1, '409 оновлює суму без автоматичної покупки')
    check(await page.locator('#surname').inputValue() === 'Тест', 'зміна підсумку зберігає контактні поля')
    await page.getByRole('button', { name: 'Підтвердити замовлення', exact: true }).click()
    await page.locator('.order-success').getByText('188,91 грн', { exact: true }).waitFor()
    check(state.checkoutCalls[1].quote_token === tokens[1] && state.checkoutCalls[0].checkout_key === state.checkoutCalls[1].checkout_key, 'повторне підтвердження використовує новий підсумок і той самий ключ')
    await context.close()
  }
  {
    const { page, context, state } = await setup()
    state.checkoutMode = 'lost'
    const quoteCount = state.quoteCalls.length
    await page.getByRole('button', { name: 'Підтвердити замовлення', exact: true }).click()
    await page.getByRole('button', { name: 'Перевірити замовлення', exact: true }).waitFor()
    await page.getByRole('checkbox').check()
    await page.getByText(/Зміни у формі до нього не застосуються/).waitFor()
    await page.locator('#surname').fill('')
    check(await page.getByRole('button', { name: 'Перевірити замовлення', exact: true }).isEnabled(), 'після втрати відповіді повтор доступний навіть із порожнім серверним кошиком')
    await page.getByRole('button', { name: 'Перевірити замовлення', exact: true }).click()
    await page.locator('.order-success').getByText('179,91 грн', { exact: true }).waitFor()
    check(state.quoteCalls.length === quoteCount, 'під час перевірки замовлення порожній кошик не перераховується')
    check(JSON.stringify(state.checkoutCalls[0]) === JSON.stringify(state.checkoutCalls[1]), 'невідомий результат перевіряється повтором незмінного payload і ключа')
    await context.close()
  }
  for (const [manual, touch] of [[true, false], [false, false], [false, true]]) {
    const { page, context, state } = await setup(390, true, touch)
    await page.locator('#city').fill('Зелене')
    await page.getByRole('option', { name: /Зелене/ }).click()
    await page.locator('#address').focus()
    const point = page.getByRole('option', { name: /Відділення №1/ })
    await point.waitFor()
    check(state.directoryQuery.get('settlement_ref') === 's1', 'відділення села шукаються за SettlementRef')
    if (manual) await page.locator('#address').fill('Відділення 2')
    else if (touch) await point.tap()
    else await point.click()
    await page.getByRole('button', { name: 'Підтвердити замовлення', exact: true }).click()
    await page.locator('.order-success').waitFor()
    const [sent] = state.checkoutCalls
    check(manual ? !sent.delivery_city_ref && !sent.delivery_warehouse_ref
      : sent.delivery_city_ref === 'c1' && sent.delivery_warehouse_ref === 'w1',
    manual ? 'ручна адреса не передає SettlementRef замість CityRef' : 'місто для села отримано з відділення')
    await context.close()
  }
  // Етап 4 аудиту: кнопка Telegram «Підтвердити · сума», склад замовлення, типова оплата з сервера.
  for (const defaultPayment of [undefined, 'card']) {
    const { page, context, state, errors } = await setup(390, false, false, true, defaultPayment)
    const button = () => page.evaluate(() => { const b = window.Telegram.WebApp.MainButton; return { text: b.text, visible: b.visible, active: b.active, progress: b.progress, handlers: b.handlers.length } })
    await page.waitForFunction(() => window.Telegram.WebApp.MainButton.text.startsWith('Підтвердити'))
    const shown = await button()
    check(shown.visible && shown.active && shown.text === 'Підтвердити · 179,91 грн' && shown.handlers === 1, 'кнопка Telegram показує суму й має один обробник')
    // Кнопка у формі лишається і в Telegram: частина клієнтів нативну кнопку не малює,
    // і покупець без неї не мав чим підтвердити замовлення (скарга з iPhone).
    check(await page.locator('.checkout-submit button').count() === 1, 'у Telegram кнопка «Підтвердити замовлення» у формі теж є')
    check(/Товар × 1\s*199,90 грн/.test(await page.locator('.summary-lines').innerText()), 'склад замовлення видно в підсумку')
    const pressed = await page.getByRole('group', { name: 'Спосіб оплати' }).locator('[aria-pressed="true"]').innerText()
    check(defaultPayment === 'card' ? /карт/i.test(pressed) : /Накладений/.test(pressed), `типова оплата: ${defaultPayment || 'без даних — накладений платіж'}`)
    await page.locator('#name').fill('Дмитро')
    await page.locator('#phone').fill('0671234567')
    await page.evaluate(() => window.Telegram.WebApp.MainButton.handlers.at(-1)())
    await page.locator('.order-success').waitFor()
    check(state.checkoutCalls.length === 1 && state.checkoutCalls[0].payment_method === (defaultPayment || 'cod'), 'кнопка Telegram оформлює замовлення з обраною оплатою')
    const haptics = await page.evaluate(() => window.__haptics)
    check(haptics.includes('medium') && haptics.includes('success'), 'натискання й успіх мають тактильний відгук')
    const after = await button()
    check(!after.visible && after.handlers === 0, 'після оформлення кнопка Telegram прихована й без обробників')
    check(errors.length === 0, `кнопка Telegram без помилок JS ${errors.join('; ')}`)
    await context.close()
  }
} finally { await browser.close() }
console.log(`BROWSER CHECKOUT: ${checks}/${checks}`)
