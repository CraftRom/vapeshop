// Новорічне оформлення сайту в реальному браузері (DOM-тести цього не бачать):
//  - сайт лишається світлим навіть у примусовій темній темі (Chrome на Android, Samsung
//    Internet, WebView): інакше підвал і картки темніють, а білий сніг світиться над ними;
//  - замет над підвалом без вертикальних швів на стиках плиток;
//  - на телефоні під підвалом немає смуги сірого тла (місце під нижню навігацію — у підвалі);
//  - сніг на всіх кнопкоподібних елементах сайту й Mini App (світла й темна тема Telegram);
//  - кулька й бурульки не заходять на текст кнопок на ширинах 320–1440;
//  - зі снігом на «слабкому телефоні» (CPU ×4) анімація така ж плавна, а відгук на дотик —
//    не більш як на 100 мс повільніший, ніж без снігу.
//
//   QA_BROWSER_SUITE=festive bash qa/run-browser.sh
import { chromium } from 'playwright'
import { serveSite, config, ORIGIN, ROOT, products } from './website-fixture.mjs'
import { pageFixture } from './paged-fixture.mjs'
import { existsSync } from 'node:fs'
import { join } from 'node:path'

if (!existsSync(join(ROOT, 'index.html'))) { console.error('website/dist is missing: run npm run build --prefix website'); process.exit(1) }

// Примусове затемнення сторінок, як у Chrome на Android з «темною темою для сайтів».
const args = ['--enable-features=WebContentsForceDark', '--force-dark-mode']
if (process.env.PLAYWRIGHT_EXECUTABLE_PATH) args.push('--no-sandbox', '--disable-dev-shm-usage')
const browser = await chromium.launch({ headless: true, args, ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH } : {}) })
let checks = 0
const failures = []
const check = (ok, label) => { checks++; console.log(`${ok ? 'PASS' : 'FAIL'} ${label}`); if (!ok) failures.push(label) }

// Пікселі знімка — у самому браузері через canvas, без бібліотек для PNG.
async function pixels(page, png) {
  return page.evaluate(async (src) => {
    const img = await new Promise((resolve, reject) => { const i = new Image(); i.onload = () => resolve(i); i.onerror = reject; i.src = src })
    const c = new OffscreenCanvas(img.width, img.height); const x = c.getContext('2d'); x.drawImage(img, 0, 0)
    const data = x.getImageData(0, 0, img.width, img.height).data
    let sum = 0, darkest = 765
    for (let i = 0; i < data.length; i += 4) { const v = data[i] + data[i + 1] + data[i + 2]; sum += v; darkest = Math.min(darkest, v) }
    return { mean: sum / (data.length / 4) / 3, darkest: darkest / 3 }
  }, 'data:image/png;base64,' + png.toString('base64'))
}

const all = (list) => list.length > 0 && list.every(Boolean)

const VIEWPORTS = [
  ['desktop', { viewport: { width: 1280, height: 800 } }],
  ['mobile', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }],
]
const blank = await (await browser.newContext()).newPage()
try {
  for (const [name, options] of VIEWPORTS) {
    const context = await browser.newContext({ ...options, colorScheme: 'dark', reducedMotion: 'reduce' })
    await context.addInitScript(() => localStorage.setItem('vapora.age-confirmed', 'true'))
    const page = await context.newPage()
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await serveSite(context, { overrides: { '/api/public/site-config': { ...config, festive: true } } })
    await page.goto(ORIGIN + '/', { waitUntil: 'networkidle' })
    await page.waitForFunction(() => document.documentElement.classList.contains('festive') && document.querySelector('.site-footer'))
    check(errors.length === 0, `${name}: без помилок JS ${errors.join('; ')}`)

    const top = await pixels(blank, await page.screenshot())
    check(top.mean > 200, `${name}: перший екран світлий у примусовій темній темі (яскравість ${top.mean.toFixed(0)})`)

    const footer = page.locator('.site-footer')
    await footer.scrollIntoViewIfNeeded()
    const box = await footer.boundingBox()
    const own = await pixels(blank, await footer.screenshot())
    check(own.mean > 200, `${name}: підвал світлий у примусовій темній темі (яскравість ${own.mean.toFixed(0)})`)

    // Нижня частина замету суцільно біла: шов на стику плиток дав би тут сіру риску.
    const drift = await pixels(blank, await page.screenshot({ clip: { x: 0, y: box.y - 3, width: box.width, height: 2 } }))
    check(drift.darkest > 235, `${name}: замет над підвалом без швів (найтемніший піксель ${drift.darkest.toFixed(0)})`)

    if (name === 'mobile') {
      const gap = await page.evaluate(() => document.documentElement.scrollHeight - (document.querySelector('.site-footer').getBoundingClientRect().bottom + scrollY))
      check(Math.abs(gap) <= 1, `${name}: підвал доходить до низу сторінки, без смуги тла (зазор ${gap.toFixed(0)}px)`)
    }

    // Сніг на всіх «кнопках», а не на частині: плитки категорій (головна), вкладки (довідка),
    // блок фільтрів (категорія). На телефоні — сніжинка біля активного розділу нижньої навігації.
    const decorated = (selector) => page.evaluate((s) => [...document.querySelectorAll(s)].map((el) => getComputedStyle(el, '::before').backgroundImage.startsWith('url(')), selector)
    check(all(await decorated('.category')), `${name}: сніг на плитках категорій`)
    await page.goto(ORIGIN + '/delivery', { waitUntil: 'networkidle' })
    check(all(await decorated('.chip')), `${name}: сніг на вкладках`)
    await page.goto(ORIGIN + '/catalog/1-ridyny', { waitUntil: 'networkidle' })
    await page.locator('article.product').first().waitFor()
    check(all(await decorated('.filters')), `${name}: сніг на блоці фільтрів`)
    // position: relative для шапки не має зсувати фільтри (на ПК у них top для «липкості»).
    const overlap = await page.evaluate(() => {
      const f = document.querySelector('.filters').getBoundingClientRect(), g = document.querySelector('.grid.products').getBoundingClientRect()
      return f.bottom > g.top && f.top < g.bottom && f.right > g.left && f.left < g.right
    })
    check(!overlap, `${name}: фільтри не наїжджають на товари`)
    if (name === 'mobile') {
      const flake = await page.evaluate(() => getComputedStyle(document.querySelector('.bottom-nav a[data-active]'), '::after').backgroundImage.startsWith('url('))
      check(flake, `${name}: сніжинка біля активного розділу нижньої навігації`)
    }
    await context.close()
  }

  // Звичайний браузер (без примусової темної теми) для вимірів геометрії й швидкодії.
  const plain = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH, args: ['--no-sandbox', '--disable-dev-shm-usage'] } : {}) })
  try {
    // Кулька й бурульки не заходять на текст жодної кнопки чи вкладки на ширинах 320–1440.
    // Текст — рамки текстових вузлів (без .sr-only); верх літер — середина рядка мінус пів кегля
    // плюс ~0.28 кегля (верх великих літер у Inter). Бурулька — найглибша точка плитки (15.5 з 18),
    // кулька — нижні 17/30 малюнка (над ними лише нитка).
    const geometry = () => [...document.querySelectorAll('.btn, .chip')].filter((el) => el.offsetParent && el.getBoundingClientRect().width).map((el) => {
      const r = el.getBoundingClientRect()
      const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT)
      const rects = []
      for (let n; (n = walker.nextNode());) if (n.textContent.trim() && !n.parentElement.closest('.sr-only')) { const range = document.createRange(); range.selectNodeContents(n); rects.push(...range.getClientRects()) }
      if (!rects.length) return null
      const text = { left: Math.min(...rects.map((x) => x.left)), right: Math.max(...rects.map((x) => x.right)), top: Math.min(...rects.map((x) => x.top)), bottom: Math.max(...rects.map((x) => x.bottom)) }
      const size = parseFloat(getComputedStyle(el).fontSize)
      const capTop = text.top + (text.bottom - text.top - size) / 2 + size * 0.28
      const cap = getComputedStyle(el, '::before')
      const icicle = r.top + parseFloat(cap.top) + parseFloat(cap.backgroundSize.split(' ')[1]) * 15.5 / 18
      const after = getComputedStyle(el, '::after')
      let ball = false
      if (after.content !== 'none' && after.backgroundImage.startsWith('url(')) {
        const w = parseFloat(after.width), h = parseFloat(after.height), left = r.right - parseFloat(after.right) - w, top = r.top + parseFloat(after.top)
        ball = left - 2 < text.right && left + w > text.left && top + h * 13 / 30 < text.bottom && top + h > capTop
      }
      return { label: `«${el.textContent.trim().slice(0, 24)}»`, icicle: capTop - icicle >= 2, ball: !ball }
    }).filter(Boolean)
    const lines = [products[2]].map((p) => ({ product_id: p.id, qty: 1, price: p.price, name: p.name }))
    for (const width of [320, 390, 768, 1024, 1440]) {
      const touch = width < 900
      const context = await plain.newContext({ viewport: { width, height: 900 }, isMobile: touch, hasTouch: touch, reducedMotion: 'reduce' })
      await context.addInitScript((items) => { localStorage.setItem('vapora.age-confirmed', 'true'); localStorage.setItem('vapora.cart', JSON.stringify(items)) }, lines)
      await serveSite(context, { overrides: { '/api/public/site-config': { ...config, festive: true } } })
      const page = await context.newPage()
      const bad = []
      for (const path of ['/', '/catalog/1-ridyny', '/product/3-pozytsiia-3', '/cart', '/delivery']) {
        await page.goto(ORIGIN + path, { waitUntil: 'networkidle' })
        for (const item of await page.evaluate(geometry)) {
          if (!item.icicle) bad.push(`${path} ${item.label} бурульки`)
          if (!item.ball) bad.push(`${path} ${item.label} кулька`)
        }
      }
      check(bad.length === 0, `${width}px: кулька й сніг не заходять на текст кнопок ${bad.slice(0, 4).join('; ')}`)
      await context.close()
    }

    // «Слабкий телефон» (CPU ×4): зі снігом анімація така ж плавна, а відгук на дотик лише трохи
    // повільніший, ніж без снігу. Порівнюємо з тією самою сторінкою без снігу на тій самій машині:
    // абсолютні цифри залежать від машини CI, а різниця — від снігу.
    const measure = async (festive) => {
      const context = await plain.newContext({ viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true })
      await context.addInitScript(() => localStorage.setItem('vapora.age-confirmed', 'true'))
      await serveSite(context, { overrides: { '/api/public/site-config': { ...config, festive } } })
      const page = await context.newPage()
      await page.goto(ORIGIN + '/catalog/1-ridyny', { waitUntil: 'networkidle' })
      if (festive) await page.locator('.snow i').first().waitFor({ state: 'attached' })
      await (await context.newCDPSession(page)).send('Emulation.setCPUThrottlingRate', { rate: 4 })
      await page.evaluate(() => { window.__inp = 0; new PerformanceObserver((list) => { for (const e of list.getEntries()) if (e.interactionId) window.__inp = Math.max(window.__inp, e.duration) }).observe({ type: 'event', durationThreshold: 16, buffered: true }) })
      const fps = await page.evaluate(() => new Promise((resolve) => { let frames = 0; const end = performance.now() + 3000; const tick = (now) => { frames++; if (now < end) requestAnimationFrame(tick); else resolve(frames / 3) }; requestAnimationFrame(tick) }))
      for (let i = 0; i < 3; i++) { await page.locator('.filters summary').tap(); await page.waitForTimeout(300) }
      await page.waitForTimeout(300)
      const inp = await page.evaluate(() => window.__inp)
      await context.close()
      return { fps, inp }
    }
    const without = await measure(false)
    const snow = await measure(true)
    console.log(`INFO телефон, CPU ×4: без снігу ${without.fps.toFixed(0)} кадрів/с, INP ${without.inp} мс; зі снігом ${snow.fps.toFixed(0)} кадрів/с, INP ${snow.inp} мс`)
    check(snow.fps >= without.fps * 0.8, `телефон, CPU ×4: сніг не гальмує анімацію (${snow.fps.toFixed(0)} проти ${without.fps.toFixed(0)} кадрів/с без снігу, допуск −20 %)`)
    check(snow.inp > 0 && snow.inp - without.inp <= 100, `телефон, CPU ×4: сніг додає до відгуку на дотик ${snow.inp - without.inp} мс (допуск 100 мс)`)
  } finally {
    await plain.close()
  }

  // Mini App (dev-сервер з qa/run-browser.sh): у сезон сніг на тих самих ролях, що й на сайті —
  // плитки категорій, «Видалити» в кошику, «Оформити» в нижній панелі (з кулькою), в обох темах Telegram.
  const MINI = (process.env.MINIAPP_URL || 'http://127.0.0.1:5174') + '/app/'
  const goods = Array.from({ length: 4 }, (_, i) => ({ id: i + 1, name: `Товар ${i + 1}`, price: String(200 + i * 30), stock: 5 }))
  const mini = (path) => {
    if (path.endsWith('/config')) return { age_confirmed: true, min_age: 18, shop_name: 'ELFAR', currency: 'грн', festive: true, delivery_methods: ['Нова пошта'], payment_methods: ['Накладений платіж'] }
    if (path.endsWith('/cart')) return { lines: [{ product_id: 1, name: goods[0].name, qty: 1, stock: 5, price: '200', line_total: '200' }], subtotal: '200' }
    if (path.endsWith('/categories')) return [{ id: 1, name: 'Рідини', products_count: 4 }]
    if (path.endsWith('/products')) return goods
    if (path.endsWith('/profile')) return { first_name: 'Олена', bonus_balance: '0', orders_count: 0 }
    return []
  }
  for (const colorScheme of ['light', 'dark']) {
    const page = await browser.newPage({ viewport: { width: 390, height: 844 }, reducedMotion: 'reduce' })
    const errors = []
    page.on('pageerror', (error) => errors.push(error.message))
    await page.addInitScript((scheme) => {
      window.Telegram = { WebApp: { initData: 'user=%7B%22id%22%3A123%7D&auth_date=1&hash=test', platform: 'tdesktop', colorScheme: scheme, initDataUnsafe: { user: { id: 123 } }, ready() {}, expand() {}, disableVerticalSwipes() {}, onEvent() {}, offEvent() {} } }
    }, colorScheme)
    await page.route('https://telegram.org/**', (route) => route.fulfill({ body: '' }))
    await page.route('**/api/**', (route) => route.fulfill({ json: pageFixture(route, mini(new URL(route.request().url()).pathname)) }))
    await page.goto(MINI)
    await page.locator('.store-card').first().waitFor()
    const cap = (selector, pseudo = '::before') => page.evaluate(([s, p]) => [...document.querySelectorAll(s)].map((el) => getComputedStyle(el, p).backgroundImage.startsWith('url(')), [selector, pseudo])
    const label = `Mini App ${colorScheme}`
    check(await page.evaluate(() => document.documentElement.classList.contains('festive')), `${label}: новорічний режим з налаштувань`)
    check(all(await cap('.category-tile')), `${label}: сніг на плитках категорій`)
    check(all(await cap('.bar > button')) && all(await cap('.bar > button', '::after')), `${label}: сніг і кулька на «Оформити»`)
    await page.getByRole('navigation', { name: 'Розділи магазину' }).getByRole('button', { name: /Кошик/ }).click()
    await page.locator('.cart-remove').first().waitFor()
    check(all(await cap('.cart-remove')), `${label}: сніг на «Видалити»`)
    check(errors.length === 0, `${label}: без помилок JS ${errors.join('; ')}`)
    await page.close()
  }
} finally {
  await browser.close()
}
console.log(`website festive: ${checks - failures.length}/${checks}`)
if (failures.length) {
  console.error('FAILED:\n' + failures.join('\n'))
  process.exit(1)
}
