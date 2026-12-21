// Новорічне оформлення сайту в реальному браузері (DOM-тести цього не бачать):
//  - сайт лишається світлим навіть у примусовій темній темі (Chrome на Android, Samsung
//    Internet, WebView): інакше підвал і картки темніють, а білий сніг світиться над ними;
//  - замет над підвалом без вертикальних швів на стиках плиток;
//  - на телефоні під підвалом немає смуги сірого тла (місце під нижню навігацію — у підвалі).
//
//   QA_BROWSER_SUITE=festive bash qa/run-browser.sh
import { chromium } from 'playwright'
import { serveSite, config, ORIGIN, ROOT } from './website-fixture.mjs'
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
    await context.close()
  }
} finally {
  await browser.close()
}
console.log(`website festive: ${checks - failures.length}/${checks}`)
if (failures.length) {
  console.error('FAILED:\n' + failures.join('\n'))
  process.exit(1)
}
