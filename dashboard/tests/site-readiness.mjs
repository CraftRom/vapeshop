import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { SITE_ISSUES, SITE_RULES, channelState, siteIssues } from '../src/commerce.js'

const ready = { name: 'Рідина 30 мл', price: '350', photo_url: '/media/a.jpg', description: 'о'.repeat(80), category_id: 1, is_active: true }

test('form readiness mirrors the server rule (product_quality.py)', () => {
  const server = readFileSync(new URL('../../backend/shop/services/product_quality.py', import.meta.url), 'utf8')
  assert.equal(Number(server.match(/^NAME_MIN = (\d+)/m)[1]), SITE_RULES.nameMin)
  assert.equal(Number(server.match(/^DESCRIPTION_MIN = (\d+)/m)[1]), SITE_RULES.descriptionMin)
  for (const key of Object.keys(SITE_ISSUES)) assert.match(server, new RegExp(`"${key}":`), `server knows issue ${key}`)
  assert.deepEqual(siteIssues(ready), [])
  assert.deepEqual(siteIssues({ ...ready, photo_url: '', description: 'коротко', category_id: '' }), ['photo', 'description', 'category'])
  assert.deepEqual(siteIssues({ ...ready, photo_url: '', has_photo: true }), [], 'a Telegram photo counts')
  assert.deepEqual(siteIssues({ ...ready, description: ' '.repeat(90) }), ['description'], 'whitespace is not a description')
})

test('channel state explains why a product is missing on the site or in the Mini App', () => {
  const old = channelState({ ...ready, site_issues: ['photo'], on_site: true, in_miniapp: true })
  assert.equal(old.site.label, 'Потребує уваги')
  assert.equal(old.miniapp.label, 'Показується')
  assert.equal(channelState({ ...ready, site_issues: [], on_site: false }).site.label, 'Категорія прихована на сайті')
  assert.equal(channelState({ ...ready, site_issues: [], in_miniapp: false }).miniapp.label, 'Категорія прихована в Mini App')
  assert.equal(channelState({ ...ready, is_active: false, site_issues: [] }).site.label, 'Прихований')
})
