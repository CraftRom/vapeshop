// Новорічне оформлення сайту в реальному браузері (DOM-тести цього не бачать):
//  - сайт лишається світлим навіть у примусовій темній темі (Chrome на Android, Samsung
//    Internet, WebView): інакше підвал і картки темніють, а білий сніг світиться над ними;
//  - замет над підвалом без вертикальних швів на стиках плиток;
//  - на телефоні під підвалом немає смуги сірого тла (місце під нижню навігацію — у підвалі);
//  - сніг на всіх кнопкоподібних елементах сайту й Mini App (світла й темна тема Telegram).
//
//   QA_BROWSER_SUITE=festive bash qa/run-browser.sh
import { chromium } from 'playwright'
import { serveSite, config, ORIGIN, ROOT } from './website-fixture.mjs'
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
