// Швидкість і стабільність сайту-вітрини (продакшн-збірка website/dist) на слабкому телефоні:
// CLS, LCP, обсяг JS першого екрана, кількість карток у DOM і axe без серйозних порушень.
// API підмінено нейтральними даними з затримкою, як у мобільній мережі.
import { chromium, devices } from 'playwright'
import { existsSync, mkdirSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { createRequire } from 'node:module'
import { ORIGIN, ROOT, serveSite } from './website-fixture.mjs'

const AXE = readFileSync(createRequire(import.meta.url).resolve('axe-core/axe.min.js'), 'utf8')
const output = process.env.QA_OUTPUT_DIR || new URL('./output/', import.meta.url).pathname
mkdirSync(output, { recursive: true })
if (!existsSync(join(ROOT, 'index.html'))) { console.error('website/dist is missing: run npm run build --prefix website'); process.exit(1) }

// Бюджети (мобільний, CPU ×4). LCP локально без мережі — межа з запасом до 2,5 с Google.
const BUDGET = { cls: 0.05, lcp: 2500, firstJsKb: 230, cards: 24 }
const API_DELAY = 300

const pages = [['/', 'головна'], ['/catalog', 'каталог'], ['/catalog/1-ridyny', 'категорія'], ['/catalog?page=2', 'каталог, сторінка 2'], ['/product/3-pozytsiia-3', 'товар'], ['/product/1-pozytsiia-1', 'товар, якого немає'], ['/cart', 'кошик']]
const browser = await chromium.launch({ headless: true, ...(process.env.PLAYWRIGHT_EXECUTABLE_PATH ? { executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH, args: ['--no-sandbox', '--disable-dev-shm-usage'] } : {}) })
let checks = 0
const failures = []
const check = (ok, label) => { checks++; console.log(`${ok ? 'PASS' : 'FAIL'} ${label}`); if (!ok) failures.push(label) }
try {
  for (const [path, name] of pages) {
    const context = await browser.newContext({ ...devices['Moto G4'], bypassCSP: true })
    const page = await context.newPage()
    const cdp = await context.newCDPSession(page)
    await cdp.send('Emulation.setCPUThrottlingRate', { rate: 4 })
    const errors = [], scripts = new Map()
    page.on('pageerror', (error) => errors.push(error.message))
    await context.addInitScript(() => {
      localStorage.setItem('vapora.age-confirmed', 'true')
      window.__cls = 0; window.__lcp = 0; window.__shifts = []
      const describe = (n) => !n ? '?' : n.nodeType === 1 ? n.tagName.toLowerCase() + (n.className && typeof n.className === 'string' ? '.' + n.className.trim().split(/\s+/).join('.') : '') : '#text'
      new PerformanceObserver((list) => { for (const e of list.getEntries()) if (!e.hadRecentInput) {
        window.__cls += e.value
        window.__shifts.push(`${e.value.toFixed(3)}@${Math.round(e.startTime)}: ` + e.sources.map((x) => `${describe(x.node)} y${Math.round(x.previousRect.y)}→${Math.round(x.currentRect.y)} h${Math.round(x.previousRect.height)}→${Math.round(x.currentRect.height)}`).join(', '))
      } }).observe({ type: 'layout-shift', buffered: true })
      new PerformanceObserver((list) => { for (const e of list.getEntries()) window.__lcp = e.startTime }).observe({ type: 'largest-contentful-paint', buffered: true })
    })
    await serveSite(context, { delay: API_DELAY, scripts })
    await page.goto(ORIGIN + path, { waitUntil: 'networkidle' })
    await page.waitForTimeout(1200)
    const { cls, lcp, cards, shifts, wide } = await page.evaluate(() => ({ wide: document.documentElement.scrollWidth - innerWidth, cls: window.__cls, lcp: window.__lcp, shifts: window.__shifts, cards: document.querySelectorAll('article.product').length }))
    check(errors.length === 0, `${name}: без помилок JS ${errors.join('; ')}`)
    check(cls <= BUDGET.cls, `${name}: CLS ${cls.toFixed(3)} ≤ ${BUDGET.cls}` + (cls > BUDGET.cls ? '\n    ' + shifts.join('\n    ') : ''))
    check(lcp > 0 && lcp <= BUDGET.lcp, `${name}: LCP ${Math.round(lcp)} мс ≤ ${BUDGET.lcp}`)
    check(wide <= 0, `${name}: сторінка не ширша за екран (${wide})`)
    check(cards <= BUDGET.cards + 8, `${name}: карток у DOM ${cards} (порціями по ${BUDGET.cards})`)
    if (path === '/') {
      // Перший екран головної: лише стартові шматки, без кошика й кабінету (ті приходять пізніше, у вільний час).
      const first = await page.evaluate(() => performance.getEntriesByType('resource').filter((e) => e.initiatorType === 'script' || e.name.endsWith('.js')).filter((e) => e.startTime < (window.__lcp || 1e9)).map((e) => new URL(e.name).pathname))
      const kb = first.reduce((sum, p) => sum + (scripts.get(p) || 0), 0) / 1024
      check(kb <= BUDGET.firstJsKb, `${name}: JS до LCP ${kb.toFixed(0)} кБ (без стиснення) ≤ ${BUDGET.firstJsKb}`)
      check(!first.some((p) => /\/(cart|account|content|react-markdown)-/.test(p)), `${name}: кошик/кабінет/markdown не блокують перший екран`)
    }
    await page.addScriptTag({ content: AXE })
    const violations = await page.evaluate(async () => (await axe.run(document, { runOnly: { type: 'tag', values: ['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa'] } }))
      .violations.filter((v) => ['serious', 'critical'].includes(v.impact)).map((v) => `${v.id} (${v.nodes[0]?.target.join(' ')})`))
    check(violations.length === 0, `${name}: axe без серйозних порушень ${violations.join(', ')}`)
    if (path === '/catalog/1-ridyny') {
      await page.getByRole('button', { name: /Показати ще/ }).click()
      await page.waitForFunction(() => document.querySelectorAll('section.listing article.product').length > 24)
      check(true, `${name}: «Показати ще» додає картки`)
    }
    await page.screenshot({ path: join(output, `website-vitals-${name}.png`) })
    await context.close()
  }
} finally {
  await browser.close()
}
console.log(`website vitals: ${checks - failures.length}/${checks}`)
if (failures.length) { console.error('FAILED:\n' + failures.join('\n')); process.exit(1) }
