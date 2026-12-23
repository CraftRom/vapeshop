// Візуальна регресія панелі: ключові сторінки (ПК і телефон) порівнюються з
// еталонами в qa/visual/dashboard/. Дані — dashboard-fixture.mjs, API підмінений
// у браузері, бекенд не потрібен.
//
//   node qa/browser-dashboard-visual.mjs                       — перевірка (dev-сервер панелі на :5173)
//   QA_VISUAL_UPDATE=1 node qa/browser-dashboard-visual.mjs    — переписати еталони після навмисної зміни
//   QA_GUIDE_SHOTS=1 node qa/browser-dashboard-visual.mjs      — оновити знімки довідки dashboard/public/guide/*.webp
//
// Еталони зняті на CI (ubuntu-latest + Chromium від Playwright), як і для сайту.
// Інша машина малює гліфи й емодзі інакше (до 2 % і навіть інша висота рядка),
// тому строго порівнює лише CI; локально різниця зберігається, але прогін не
// падає. Перед порівнянням обидва знімки зменшуються вчетверо (усереднення 4×4):
// дрібний шум згладжування зникає, а зсув блоку чи інший колір лишаються.
import { chromium } from 'playwright'
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs'
import { join } from 'node:path'
import { NOW, api } from './dashboard-fixture.mjs'

const HERE = new URL('./', import.meta.url).pathname
const BASE = process.env.DASHBOARD_URL || 'http://127.0.0.1:5173'
const BASELINE = join(HERE, 'visual', 'dashboard')
const GUIDE = join(HERE, '..', 'dashboard', 'public', 'guide')
const OUTPUT = join(process.env.QA_OUTPUT_DIR || join(HERE, 'output'), 'visual-dashboard')
const UPDATE = process.env.QA_VISUAL_UPDATE === '1'
const GUIDE_SHOTS = process.env.QA_GUIDE_SHOTS === '1'
// Як і для сайту: еталони зняті на CI, строго порівнює лише CI. Локально різниця
// показується й зберігається, але не валить прогін (інша машина малює гліфи інакше).
const STRICT = process.env.CI === 'true' || process.env.QA_VISUAL_STRICT === '1'
const SCALE = 4
// Комірка 4×4 «інша», якщо сума різниць каналів > CHANNEL_SUM; сторінка — якщо таких > MAX_RATIO.
const CHANNEL_SUM = 60
// Перенесений підпис чи кнопка дають ~0,2 %; шум між машинами після зменшення — близько нуля.
const MAX_RATIO = 0.0005
mkdirSync(BASELINE, { recursive: true })
mkdirSync(OUTPUT, { recursive: true })

// Шрифт Inter з qa/fonts замість системного: інакше знімок залежав би від ОС.
const FONTS = ['latin', 'latin-ext', 'cyrillic', 'cyrillic-ext']
const fontCss = FONTS.map((n) => `@font-face{font-family:QAInter;font-weight:100 900;font-display:block;src:url(/__qa/inter-${n}.woff2) format("woff2")}`).join('')
const STYLE = `${fontCss}:root{--body:QAInter,sans-serif!important;--display:QAInter,sans-serif!important;--mono:QAInter,sans-serif!important}
*,*::before,*::after{caret-color:transparent!important;transition:none!important;animation:none!important}
/* Знімок fullPage: позаекранні картки інакше лишаються порожніми. */
*{content-visibility:visible!important}
.toast-stack,.notification-nudge{display:none!important}`

// [назва, адреса, дія перед знімком, що знімати, знімок для довідки]
const PAGES = [
  ['overview', '/', null, '.commerce-workspace', 'overview'],
  ['orders', '/orders', null, null, 'orders'],
  ['catalog-categories', '/catalog?sort=category-asc', null, null, null],
  ['customers', '/customers', async (page) => { await page.locator('tbody input[type=checkbox]').nth(1).check() }, null, 'customers'],
  ['support', '/support?sort=waiting', async (page) => { await page.locator('.support-session').first().click(); await page.waitForSelector('[data-message-id]') }, null, 'support'],
]
const VIEWPORTS = [
  ['desktop', { viewport: { width: 1280, height: 860 } }],
  ['mobile', { viewport: { width: 390, height: 844 }, isMobile: true, hasTouch: true }],
]

const launch = process.env.PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH, args: ['--no-sandbox', '--disable-dev-shm-usage'] } : {}
const browser = await chromium.launch({ headless: true, ...launch })
let checks = 0
const failures = []
const check = (ok, label) => { checks++; console.log(`${ok ? 'PASS' : 'FAIL'} ${label}`); if (!ok) failures.push(label) }
const verdict = (ok, label) => STRICT || ok ? check(ok, label) : console.log(`WARN ${label} (не CI: лише для огляду)`)

async function open(device, path, before) {
  const context = await browser.newContext({ ...device, deviceScaleFactor: 1, reducedMotion: 'reduce', locale: 'uk-UA', timezoneId: 'Europe/Kyiv' })
  const unknown = new Set()
  await context.route(/\/__qa\/(inter-[\w-]+\.woff2)$/, (route) => route.fulfill({
    body: readFileSync(join(HERE, 'fonts', /\/__qa\/(inter-[\w-]+\.woff2)$/.exec(route.request().url())[1])), contentType: 'font/woff2' }))
  await context.route('**/api/**', async (route) => {
    const url = new URL(route.request().url())
    if (route.request().method() !== 'GET') return route.fulfill({ json: {} })
    const body = api(url.pathname, url.searchParams)
    if (body === undefined) { unknown.add(url.pathname); return route.fulfill({ status: 404, json: { detail: 'Немає в тестових даних' } }) }
    return route.fulfill({ json: body })
  })
  const page = await context.newPage()
  await page.clock.setFixedTime(NOW)
  const errors = []
  page.on('pageerror', (error) => errors.push(error.message))
  await page.goto(BASE + path, { waitUntil: 'networkidle' })
  await page.addStyleTag({ content: STYLE })
  await page.evaluate(() => document.fonts.ready)
  if (before) await before(page)
  await page.waitForTimeout(400)
  return { context, page, errors, unknown }
}

// Зменшення вчетверо й порівнення — у самому браузері через canvas.
async function compare(page, actual, expected) {
  return page.evaluate(async ({ a, e, scale, channelSum }) => {
    const load = (src) => new Promise((resolve, reject) => { const img = new Image(); img.onload = () => resolve(img); img.onerror = reject; img.src = src })
    const [ia, ie] = await Promise.all([load(a), load(e)])
    if (ia.width !== ie.width || ia.height !== ie.height) return { size: `${ie.width}×${ie.height} → ${ia.width}×${ia.height}` }
    const w = Math.ceil(ia.width / scale), h = Math.ceil(ia.height / scale)
    const draw = (img) => { const c = new OffscreenCanvas(w, h); const x = c.getContext('2d'); x.imageSmoothingEnabled = true; x.imageSmoothingQuality = 'high'; x.drawImage(img, 0, 0, w, h); return x.getImageData(0, 0, w, h) }
    const da = draw(ia), de = draw(ie)
    let diff = 0
    const out = new ImageData(w, h)
    for (let i = 0; i < da.data.length; i += 4) {
      const d = Math.abs(da.data[i] - de.data[i]) + Math.abs(da.data[i + 1] - de.data[i + 1]) + Math.abs(da.data[i + 2] - de.data[i + 2])
      if (d > channelSum) { diff++; out.data.set([230, 30, 60, 255], i) } else out.data.set([de.data[i], de.data[i + 1], de.data[i + 2], 60], i)
    }
    let png = null
    if (diff) {
      const c = new OffscreenCanvas(w, h); c.getContext('2d').putImageData(out, 0, 0)
      const blob = await c.convertToBlob({ type: 'image/png' })
      png = await new Promise((resolve) => { const r = new FileReader(); r.onload = () => resolve(String(r.result).split(',')[1]); r.readAsDataURL(blob) })
    }
    return { diff, total: w * h, png }
  }, { a: actual, e: expected, scale: SCALE, channelSum: CHANNEL_SUM })
}

// Знімок для довідки: робоча область без бокового меню, 1400×960, WebP.
async function guideShot(blank, path, before, name) {
  const { context, page, errors } = await open({ viewport: { width: 1644, height: 960 } }, path, before)
  const png = await page.locator('main.main').screenshot({ animations: 'disabled', caret: 'hide' })
  await context.close()
  check(errors.length === 0, `довідка ${name}: без помилок JS ${errors.join('; ')}`)
  const webp = await blank.evaluate(async (src) => {
    const img = await new Promise((resolve, reject) => { const i = new Image(); i.onload = () => resolve(i); i.onerror = reject; i.src = src })
    const c = new OffscreenCanvas(1400, 960); const x = c.getContext('2d'); x.fillStyle = '#0e0c14'; x.fillRect(0, 0, 1400, 960)
    x.drawImage(img, 0, 0)
    const blob = await c.convertToBlob({ type: 'image/webp', quality: 0.86 })
    return new Uint8Array(await blob.arrayBuffer())
  }, 'data:image/png;base64,' + png.toString('base64'))
  writeFileSync(join(GUIDE, `${name}.webp`), Buffer.from(Object.values(webp)))
  console.log(`довідка: dashboard/public/guide/${name}.webp оновлено`)
}

try {
  const blank = await (await browser.newContext()).newPage()
  if (GUIDE_SHOTS) {
    for (const [, path, before, , guide] of PAGES) if (guide) await guideShot(blank, path, before, guide)
  } else {
    for (const [vname, device] of VIEWPORTS) {
      for (const [name, path, before, target] of PAGES) {
        const label = `${name}-${vname}`
        const { context, page, errors, unknown } = await open(device, path, before)
        const shot = target
          ? await page.locator(target).screenshot({ animations: 'disabled', caret: 'hide' })
          : await page.screenshot({ fullPage: true, animations: 'disabled', caret: 'hide' })
        await context.close()
        if (process.env.CI === 'true') { // ТИМЧАСОВО: знімки CI в журнал
          const b64 = (await import('node:zlib')).gzipSync(shot).toString('base64')
          for (let i = 0; i < b64.length; i += 60000) console.log(`QA_PNG ${label} ${i / 60000} ${b64.slice(i, i + 60000)}`)
        }
        check(errors.length === 0, `${label}: без помилок JS ${errors.join('; ')}`)
        if (unknown.size) console.log(`INFO ${label}: без тестових даних — ${[...unknown].join(', ')}`)
        const file = join(BASELINE, `${label}.png`)
        if (UPDATE || !existsSync(file)) {
          writeFileSync(file, shot)
          check(UPDATE, `${label}: ${UPDATE ? 'еталон оновлено' : 'немає еталона — створено, перевірте й закомітьте'}`)
          continue
        }
        const result = await compare(blank, 'data:image/png;base64,' + shot.toString('base64'), 'data:image/png;base64,' + readFileSync(file).toString('base64'))
        if (result.size) {
          writeFileSync(join(OUTPUT, `${label}.actual.png`), shot)
          verdict(false, `${label}: змінився розмір ${result.size}`)
          continue
        }
        const ratio = result.diff / result.total
        if (result.diff) {
          writeFileSync(join(OUTPUT, `${label}.actual.png`), shot)
          writeFileSync(join(OUTPUT, `${label}.diff.png`), Buffer.from(result.png, 'base64'))
        }
        verdict(ratio <= MAX_RATIO, `${label}: відрізняється ${(ratio * 100).toFixed(2)}% (допуск ${(MAX_RATIO * 100).toFixed(2)}%)`)
      }
    }
  }
} finally {
  await browser.close()
}
console.log(`dashboard visual: ${checks - failures.length}/${checks}`)
if (failures.length) {
  console.error('FAILED:\n' + failures.join('\n'))
  console.error(`Знімки й різниця: ${OUTPUT}. Якщо зміна навмисна — покладіть *.actual.png з артефакту CI (shop-qa-logs, тека visual-dashboard) у qa/visual/dashboard під іменами без .actual і закомітьте.`)
  process.exit(1)
}
