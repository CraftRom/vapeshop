// Візуальна регресія сайту-вітрини: знімки ключових сторінок (ПК і телефон)
// порівнюються з еталонами в qa/visual/website/. Ловить те, чого не бачать
// DOM-тести: з'їхала сітка, зник відступ, кнопка стала іншого кольору,
// стиль одного блоку зачепив інший.
//
//   npm --prefix qa run test:visual                    — перевірка
//   QA_VISUAL_UPDATE=1 npm --prefix qa run test:visual — переписати еталони (лише знімками з CI, див. нижче)
//
// Щоб знімок не залежав від машини: шрифт Inter береться з qa/fonts (а не
// з системи), анімації вимкнені, час зафіксований, дані — з website-fixture.
// Зірки рейтингу (символ ★, якого немає в Inter) замасковані: їх малює
// системний шрифт, різний на різних машинах. Відмінності зберігаються в
// qa/output/visual; як оновлювати еталони — qa/README.md.
import { chromium } from 'playwright'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { ORIGIN, ROOT, config, products, serveSite } from './website-fixture.mjs'

const HERE = new URL('./', import.meta.url).pathname
const BASELINE = join(HERE, 'visual', 'website')
const OUTPUT = join(process.env.QA_OUTPUT_DIR || join(HERE, 'output'), 'visual')
const UPDATE = process.env.QA_VISUAL_UPDATE === '1'
// Еталони зняті на CI (ubuntu-latest + Chromium від Playwright). Інша машина
// растеризує гліфи трохи інакше — до 3 % пікселів, що не відрізнити порогом від
// справжньої зміни в 2 px. Тому строго порівнює лише CI; локально різниця
// показується й зберігається в qa/output/visual, але не валить прогін.
const STRICT = process.env.CI === 'true' || process.env.QA_VISUAL_STRICT === '1'
// Піксель відрізняється, якщо сума різниць каналів > CHANNEL_SUM; сторінка —
// якщо таких пікселів більше за MAX_RATIO.
const CHANNEL_SUM = 96
const MAX_RATIO = 0.003
mkdirSync(BASELINE, { recursive: true })
mkdirSync(OUTPUT, { recursive: true })
if (!existsSync(join(ROOT, 'index.html'))) { console.error('website/dist is missing: run npm run build --prefix website'); process.exit(1) }

const FONTS = {
  latin: 'U+0000-00FF, U+0131, U+0152-0153, U+02BB-02BC, U+02C6, U+02DA, U+02DC, U+0304, U+0308, U+0329, U+2000-206F, U+20AC, U+2122, U+2191, U+2193, U+2212, U+2215, U+FEFF, U+FFFD',
  'latin-ext': 'U+0100-02BA, U+02BD-02C5, U+02C7-02CC, U+02CE-02D7, U+02DD-02FF, U+0304, U+0308, U+0329, U+1D00-1DBF, U+1E00-1E9F, U+1EF2-1EFF, U+2020, U+20A0-20AB, U+20AD-20C4, U+2113, U+2C60-2C7F, U+A720-A7FF',
  cyrillic: 'U+0301, U+0400-045F, U+0490-0491, U+04B0-04B1, U+2116',
  'cyrillic-ext': 'U+0460-052F, U+1C80-1C8A, U+20B4, U+2DE0-2DFF, U+A640-A69F, U+FE2E-FE2F',
}
const files = Object.fromEntries(Object.keys(FONTS).map((n) => [`/__qa/inter-${n}.woff2`, join(HERE, 'fonts', `inter-${n}.woff2`)]))
const head = '<style>' + Object.entries(FONTS).map(([n, range]) =>
  `@font-face{font-family:Inter;font-style:normal;font-weight:100 900;font-display:block;src:url(/__qa/inter-${n}.woff2) format("woff2");unicode-range:${range}}`).join('') +
  '*,*::before,*::after{caret-color:transparent!important}</style>'

const cart = [products[2], products[4]].map((p) => ({ product_id: p.id, qty: p.id === 3 ? 2 : 1, price: p.price, name: p.name }))
const PAGES = [
  ['home', '/'],
  ['catalog', '/catalog'],
  ['category', '/catalog/1-ridyny'],
  ['product', '/product/3-pozytsiia-3'],
  ['cart', '/cart', cart],
  ['checkout', '/checkout', cart],
  // Новорічний режим: шапки снігу, кульки, замет над підвалом, сніжинка в навігації. Падаючого
  // снігу на знімку немає (reducedMotion: reduce) — він випадковий і рухається.
  ['home-festive', '/', null, { festive: true }],
  ['product-festive', '/product/3-pozytsiia-3', null, { festive: true }],
]
const VIEWPORTS = [
  ['desktop', { viewport: { width: 1280, height: 800 } }],
  ['mobile', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }],
]

const launch = process.env.PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH, args: ['--no-sandbox', '--disable-dev-shm-usage'] } : {}
const browser = await chromium.launch({ headless: true, ...launch })
let checks = 0
const failures = []
const check = (ok, label) => { checks++; console.log(`${ok ? 'PASS' : 'FAIL'} ${label}`); if (!ok) failures.push(label) }
const verdict = (ok, label) => STRICT || ok ? check(ok, label) : console.log(`WARN ${label} (не CI: лише для огляду)`)

// Порівняння в самому браузері через canvas — без окремих бібліотек для PNG.
async function compare(page, actual, expected) {
  return page.evaluate(async ({ a, e, channelSum }) => {
    const load = (src) => new Promise((resolve, reject) => { const img = new Image(); img.onload = () => resolve(img); img.onerror = reject; img.src = src })
    const [ia, ie] = await Promise.all([load(a), load(e)])
    if (ia.width !== ie.width || ia.height !== ie.height) return { size: `${ie.width}×${ie.height} → ${ia.width}×${ia.height}` }
    const draw = (img) => { const c = new OffscreenCanvas(img.width, img.height); const x = c.getContext('2d'); x.drawImage(img, 0, 0); return x.getImageData(0, 0, img.width, img.height) }
    const da = draw(ia), de = draw(ie)
    const out = new ImageData(ia.width, ia.height)
    let diff = 0
    for (let i = 0; i < da.data.length; i += 4) {
      const d = Math.abs(da.data[i] - de.data[i]) + Math.abs(da.data[i + 1] - de.data[i + 1]) + Math.abs(da.data[i + 2] - de.data[i + 2])
      if (d > channelSum) { diff++; out.data.set([230, 30, 60, 255], i) }
      else out.data.set([de.data[i], de.data[i + 1], de.data[i + 2], 40], i)
    }
    let png = null
    if (diff) {
      const c = new OffscreenCanvas(ia.width, ia.height); c.getContext('2d').putImageData(out, 0, 0)
      const blob = await c.convertToBlob({ type: 'image/png' })
      png = await new Promise((resolve) => { const r = new FileReader(); r.onload = () => resolve(String(r.result).split(',')[1]); r.readAsDataURL(blob) })
    }
    return { diff, total: da.data.length / 4, png }
  }, { a: actual, e: expected, channelSum: CHANNEL_SUM })
}

try {
  const blank = await (await browser.newContext()).newPage()
  for (const [vname, device] of VIEWPORTS) {
    for (const [name, path, lines, siteConfig] of PAGES) {
      const label = `${name}-${vname}`
      const context = await browser.newContext({ ...device, deviceScaleFactor: 1, reducedMotion: 'reduce', locale: 'uk-UA', timezoneId: 'Europe/Kyiv', colorScheme: 'light', bypassCSP: true })
      await context.addInitScript((cartLines) => {
        localStorage.setItem('vapora.age-confirmed', 'true')
        if (cartLines) localStorage.setItem('vapora.cart', JSON.stringify(cartLines))
        // Воронка й аналітика в знімку не потрібні; Do Not Track їх вимикає.
        Object.defineProperty(navigator, 'doNotTrack', { get: () => '1' })
      }, lines || null)
      const page = await context.newPage()
      await page.clock.setFixedTime(new Date('2026-12-15T12:00:00+02:00'))
      const errors = []
      page.on('pageerror', (error) => errors.push(error.message))
      await serveSite(context, { head, files, overrides: siteConfig ? { '/api/public/site-config': { ...config, ...siteConfig } } : {} })
      await page.goto(ORIGIN + path, { waitUntil: 'networkidle' })
      await page.evaluate(async () => {
        await document.fonts.ready
        // Ліниві фото нижче першого екрана інакше так і не завантажаться для fullPage-знімка.
        for (const img of document.images) img.loading = 'eager'
        const pending = [...document.images].filter((img) => !img.complete).map((img) => new Promise((r) => { img.onload = img.onerror = r }))
        await Promise.race([Promise.all(pending), new Promise((r) => setTimeout(r, 3000))])
      })
      await page.waitForTimeout(300)
      const shot = await page.screenshot({ fullPage: true, animations: 'disabled', caret: 'hide', mask: [page.locator('.stars')], maskColor: '#c8c8c8' })
      await context.close()
      check(errors.length === 0, `${label}: без помилок JS ${errors.join('; ')}`)

      if (process.env.QA_VISUAL_EMIT === '1') { const b = shot.toString('base64'); for (let i = 0; i * 20000 < b.length; i++) console.log(`@@VIS ${label} ${i} ${b.slice(i * 20000, (i + 1) * 20000)}`) }
      const file = join(BASELINE, `${label}.png`)
      if (UPDATE || !existsSync(file)) {
        writeFileSync(file, shot)
        check(UPDATE, `${label}: ${UPDATE ? 'еталон оновлено' : 'немає еталона — створено, перевірте й закомітьте'}`)
        continue
      }
      const result = await compare(blank, 'data:image/png;base64,' + shot.toString('base64'), 'data:image/png;base64,' + readFileSync(file).toString('base64'))
      if (result.size) {
        writeFileSync(join(OUTPUT, `${label}.actual.png`), shot)
        verdict(false, `${label}: змінився розмір сторінки ${result.size}`)
        continue
      }
      const ratio = result.diff / result.total
      if (result.diff) {
        writeFileSync(join(OUTPUT, `${label}.actual.png`), shot)
        writeFileSync(join(OUTPUT, `${label}.diff.png`), Buffer.from(result.png, 'base64'))
      }
      verdict(ratio <= MAX_RATIO, `${label}: відрізняється ${(ratio * 100).toFixed(2)}% пікселів (допуск ${(MAX_RATIO * 100).toFixed(1)}%)`)
    }
  }
} finally {
  await browser.close()
}
console.log(`website visual: ${checks - failures.length}/${checks}`)
if (failures.length) {
  console.error('FAILED:\n' + failures.join('\n'))
  console.error(`Знімки й різниця: ${OUTPUT} (на CI — в артефакті shop-qa-logs, тека visual). Якщо зміна навмисна — покладіть *.actual.png з артефакту CI в qa/visual/website під іменами без .actual і закомітьте.`)
  process.exit(1)
}
