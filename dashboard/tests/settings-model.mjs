import assert from 'node:assert/strict'
import {
  categoryFor, changedSettings, envChangeText, envDraftSet, envMatches, envPayload,
  SETTINGS_CATEGORIES, SETTINGS_SECTIONS,
} from '../src/settingsModel.js'
const allowed = new Set(['shop_name', 'bonus_enabled', 'salesdrive_api_key'])
const initial = { shop_name: 'A', bonus_enabled: true, salesdrive_api_connected: true }
assert.deepEqual(changedSettings(initial, initial, allowed), {})
assert.deepEqual(changedSettings({ ...initial, bonus_enabled: false }, initial, allowed), { bonus_enabled: false })
assert.deepEqual(changedSettings({ ...initial, salesdrive_api_key: '' }, initial, allowed), { salesdrive_api_key: '' })
assert.deepEqual(changedSettings({ ...initial, salesdrive_api_connected: false }, initial, allowed), {})
assert.equal(categoryFor('Бонуси'), 'loyalty')
assert.ok(!SETTINGS_CATEGORIES.some((item) => item.id === 'automation'), 'автовідповіді прибрано з панелі')
assert.equal(categoryFor('SalesDrive'), 'integrations')
assert.equal(new Set(SETTINGS_CATEGORIES.map((item) => item.id)).size, SETTINGS_CATEGORIES.length)

// Логічні групи: кожен розділ належить відомій секції, доставка й сайт — окремо
const sections = new Set(SETTINGS_SECTIONS.map((s) => s.id))
assert.ok(SETTINGS_CATEGORIES.every((c) => sections.has(c.section) && c.icon && c.description))
assert.equal(categoryFor('Доставка'), 'delivery')
assert.equal(categoryFor('Сайт: домен і вхід'), 'site')
assert.equal(categoryFor('Тихі години'), 'messaging')
assert.equal(categoryFor('Бекапи'), 'system')
assert.ok(SETTINGS_CATEGORIES.find((c) => c.id === 'env').sysadmin, 'ENV — лише системний адміністратор')

// ENV: чернетка → запит
const plain = { field: 'log_level', key: 'LOG_LEVEL', value: 'INFO', secret: false, label: 'Рівень журналу', source: 'env', set: true }
const secret = { field: 'jwt_secret', key: 'JWT_SECRET', value: null, secret: true, set: true, source: 'env', locked: false }
let draft = envDraftSet({}, 'log_level', { value: 'INFO' }, plain)
assert.deepEqual(draft, {}, 'те саме значення — не зміна')
draft = envDraftSet(draft, 'log_level', { value: 'DEBUG' }, plain)
draft = envDraftSet(draft, 'jwt_secret', { value: '' }, secret)
assert.deepEqual(Object.keys(draft), ['log_level'], 'порожній секрет не надсилається')
draft = envDraftSet(draft, 'jwt_secret', { generate: true }, secret)
draft = envDraftSet(draft, 'cron_secret', { reset: true }, { ...secret, field: 'cron_secret' })
assert.deepEqual(envPayload(draft), { set: { log_level: 'DEBUG', cron_secret: null }, generate: ['jwt_secret'] })
assert.equal(envChangeText(plain, { value: 'DEBUG' }), 'INFO → DEBUG')
assert.equal(envChangeText(secret, { value: 'super-secret-value' }), 'нове значення (приховано)')
assert.ok(!envChangeText(secret, { value: 'super-secret-value' }).includes('super'), 'секрет не показується')
assert.ok(envMatches(plain, 'журнал') && envMatches(plain, 'log_') && !envMatches(plain, 'bot'))
assert.ok(envMatches(secret, '', 'secret') && !envMatches(plain, '', 'secret') && !envMatches(plain, '', 'panel'))
console.log('SETTINGS MODEL: 22/22')
