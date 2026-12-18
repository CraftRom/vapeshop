import { chromium } from 'playwright'
import assert from 'node:assert/strict'

const browser = await chromium.launch({ executablePath: process.env.PLAYWRIGHT_EXECUTABLE_PATH, args: ['--no-sandbox'] })
try {
  for (const width of [320, 1280]) {
    const page = await browser.newPage({ viewport: { width, height: 900 } })
    page.setDefaultTimeout(12000)
    const errors = []
    page.on('pageerror', error => errors.push(error.message))
    const offers = [{
      id: 8, title: 'Три товари з безкоштовною доставкою', categories: { 1: 'Аксесуари' },
      origin: 'broadcast', status: 'scheduled', revision: 1, enabled: true, min_qty: 3, min_amount: 0,
      starts_on: '2099-01-01', ends_on: '2099-12-31', broadcasts: [{ id: 5, title: 'Для постійних клієнтів', status: 'draft' }],
    }]
    await page.route('**/api/**', async route => {
      const req = route.request()
      const { pathname, searchParams } = new URL(req.url())
      let data = {}
      if (pathname.endsWith('/auth/session')) data = { role: 'admin', name: 'QA', csrf_token: 'qa' }
      else if (pathname.endsWith('/categories')) data = [{ id: 1, name: 'Аксесуари' }]
      else if (pathname.includes('/promos/shipping')) {
        if (req.method() === 'GET') data = offers
        else {
          const post = req.method() === 'POST'
          const body = req.postData() ? req.postDataJSON() : null
          const row = post ? { id: 9, revision: 0, broadcasts: [] } : offers[0]
          if (!post) assert.equal(Number(body?.revision || searchParams.get('revision')), row.revision)
          if (body) {
            assert.deepEqual(body.category_ids, [1])
            Object.assign(row, body, { categories: { 1: 'Аксесуари' } })
          } else {
            row.enabled = searchParams.get('enabled') === 'true'
            if (searchParams.get('start_now') === 'true') row.starts_on = '2024-01-01'
          }
          row.status = searchParams.get('archived') === 'true' ? 'archived' : row.enabled ? 'active' : 'paused'
          row.revision++
          if (post) offers.push(row)
          data = row
        }
      } else if (pathname.includes('notifications')) data = { items: [], unread: 0 }
      else if (pathname.includes('statuses')) data = { statuses: [] }
      await route.fulfill({ json: data })
    })
    await page.goto('http://127.0.0.1:5173/promotions?offer=8')
    const dialog = page.getByRole('dialog')
    const click = (scope, name) => scope.getByRole('button', { name, exact: true }).click()
    const fits = async () => assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth &&
      [...document.querySelectorAll('.modal, .offer-card')].every(el => el.scrollWidth <= el.clientWidth + 1)), 'overflow at ' + width)
    const card = page.locator('.offer-card')
    await card.locator('summary').click()
    await card.getByText(/Для постійних/).waitFor()
    await click(card, 'Активувати зараз')
    await fits()
    await click(dialog, 'Активувати зараз')
    await click(card, 'Редагувати')
    await dialog.getByLabel('Аксесуари').waitFor()
    await fits()
    await dialog.getByLabel('Від кількості').fill('4')
    await click(dialog, 'Зберегти зміни')
    await card.getByText('Від 4 шт.').waitFor()
    await click(page, '← Усі акції')
    await page.getByLabel('Джерело акції').selectOption('broadcast')
    await fits()
    if (process.env.QA_OFFER_SHOT) await page.locator(".toast").waitFor({ state: "hidden" })
    if (process.env.QA_OFFER_SHOT) await page.screenshot({ path: process.env.QA_OFFER_SHOT + width + '.png', fullPage: true })
    await click(card, 'Призупинити')
    await click(dialog, 'Призупинити')
    await click(card, 'Активувати')
    await card.locator('.state-badge').getByText(/Активна/).waitFor()
    await click(card, 'В архів')
    await click(dialog, 'В архів')
    await page.getByRole('button', { name: /Архів 1/ }).click()
    await click(card, 'Відновити')
    await card.getByText(/Призупинена/).waitFor()
    await click(card, 'Дублювати')
    await click(dialog, 'Створити акцію')
    await card.getByText(/копія/).waitFor()
    assert.equal(offers[1].origin, 'dashboard')
    assert.equal(offers[1].enabled, false)
    assert.deepEqual(errors, [])
    console.log('PASS promotions ' + width)
    await page.close()
  }
} finally {
  await browser.close()
}
