// Розділи налаштувань. Порядок і групування — за тим, як про них думає
// людина: спершу сам магазин, далі канали продажу, наприкінці технічне.
export const SETTINGS_SECTIONS = [
  { id: 'business', label: 'Робота магазину' },
  { id: 'channels', label: 'Канали продажу' },
  { id: 'tech', label: 'Технічне' },
]

export const SETTINGS_CATEGORIES = [
  { id: 'store', section: 'business', icon: '🏪', label: 'Магазин і оплата', description: 'Назва, валюта, вік, реквізити продавця й оплата' },
  { id: 'delivery', section: 'business', icon: '📦', label: 'Доставка', description: 'Нова пошта, курʼєр, вартість і накладений платіж' },
  { id: 'loyalty', section: 'business', icon: '🎁', label: 'Бонуси та знижки', description: 'Бонусний рахунок, реферальна програма, знижка від суми' },
  { id: 'site', section: 'channels', icon: '🌐', label: 'Сайт', description: 'Публічний сайт, блог, домен і вхід через Google' },
  { id: 'telegram', section: 'channels', icon: '✈️', label: 'Telegram і бот', description: 'Група для замовлень, менеджери, бот і Mini App' },
  { id: 'messaging', section: 'channels', icon: '📣', label: 'Розсилки', description: 'Темп відправки й тихі години' },
  { id: 'integrations', section: 'tech', icon: '🔗', label: 'Інтеграції', description: 'SalesDrive: CRM, статуси й довідники' },
  { id: 'system', section: 'tech', icon: '🛠️', label: 'Система', description: 'Модулі, бекапи й стан сервера' },
  { id: 'env', section: 'tech', icon: '🔐', label: 'Змінні оточення', description: 'ENV сервера: зміни з підтвердженням паролем', sysadmin: true },
]

const CATEGORY_OF = {
  'Магазин': 'store', 'Реквізити продавця': 'store', 'Оплата': 'store',
  'Доставка': 'delivery',
  'Бонуси': 'loyalty', 'Реферальна програма': 'loyalty', 'Знижка за суму': 'loyalty',
  'Сайт': 'site', 'Сайт: домен і вхід': 'site',
  'Telegram-група': 'telegram', 'Бот і Mini App': 'telegram',
  'Розсилки': 'messaging', 'Тихі години': 'messaging',
  'SalesDrive': 'integrations',
}

export function categoryFor(title) {
  return CATEGORY_OF[title] || 'system'
}

export function changedSettings(form, initial, allowed) {
  if (!form || !initial) return {}
  return Object.fromEntries([...allowed]
    .filter((key) => form[key] !== undefined && String(form[key]) !== String(initial[key]))
    .map((key) => [key, form[key]]))
}

// ------------------------------------------------------------------ ENV

export const ENV_SOURCES = {
  panel: { label: 'змінено в панелі', tone: 'info' },
  env: { label: 'з .env', tone: 'neutral' },
  default: { label: 'за замовчуванням', tone: 'neutral' },
}

export const ENV_FILTERS = [
  { id: 'all', label: 'Усі' },
  { id: 'panel', label: 'Змінені в панелі' },
  { id: 'secret', label: 'Секрети' },
  { id: 'empty', label: 'Не задані' },
  { id: 'locked', label: 'Лише на сервері' },
]

/** Чернетка ENV → тіло запиту PUT /settings/env.
 *
 * Значення секретів не мають попередніх значень у браузері, тож для них
 * чернетка — це лише «нове значення», «згенерувати» або «повернути .env».
 */
export function envPayload(draft) {
  const set = {}
  const generate = []
  for (const [field, change] of Object.entries(draft || {})) {
    if (change.generate) generate.push(field)
    else if (change.reset) set[field] = null
    else set[field] = change.value
  }
  return { set, generate }
}

/** Що реально змінюється: однакове з поточним значення відкидаємо. */
export function envDraftSet(draft, field, change, item) {
  const next = { ...draft }
  const plain = change && !change.generate && !change.reset
  const same = plain && !item.secret && String(change.value) === String(item.value ?? '')
  const emptySecret = plain && item.secret && change.value === ''
  if (!change || same || emptySecret) delete next[field]
  else next[field] = change
  return next
}

export function envMatches(item, query, filter = 'all') {
  if (filter === 'panel' && item.source !== 'panel') return false
  if (filter === 'secret' && !item.secret) return false
  if (filter === 'empty' && item.set) return false
  if (filter === 'locked' && !item.locked) return false
  const needle = String(query || '').trim().toLocaleLowerCase('uk-UA')
  if (!needle) return true
  return [item.key, item.label, item.hint].filter(Boolean).join(' ').toLocaleLowerCase('uk-UA').includes(needle)
}

/** Опис зміни для вікна підтвердження. Значення секретів не показуються ніколи. */
export function envChangeText(item, change) {
  if (change.generate) return 'новий ключ згенерує сервер'
  if (change.reset) return 'повернути значення з .env'
  if (item.secret) return 'нове значення (приховано)'
  const show = (value) => (value === '' || value === null || value === undefined ? '—' : String(value))
  return `${show(item.value)} → ${show(change.value)}`
}
