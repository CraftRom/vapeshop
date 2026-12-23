/* Сортування списків панелі.
 *
 * Значення — рядок «поле-напрям» (наприклад «spent-desc»), як його приймає
 * сервер. Порожній рядок означає порядок за замовчуванням — так адреса
 * сторінки лишається чистою, а старі посилання працюють як раніше.
 */

export function parseSort(value, fallback) {
  const raw = value || fallback || ''
  const at = raw.lastIndexOf('-')
  if (at <= 0) return { field: raw, dir: 'desc' }
  const dir = raw.slice(at + 1)
  return dir === 'asc' || dir === 'desc' ? { field: raw.slice(0, at), dir } : { field: raw, dir: 'desc' }
}

/** Наступне значення після кліку на заголовок колонки. */
export function nextSort(value, field, { fallback = '', firstDir = 'desc' } = {}) {
  const current = parseSort(value, fallback)
  const dir = current.field === field ? (current.dir === 'desc' ? 'asc' : 'desc') : firstDir
  const next = `${field}-${dir}`
  return next === fallback ? '' : next
}

/** aria-sort для заголовка колонки. */
export function ariaSort(value, field, fallback = '') {
  const current = parseSort(value, fallback)
  if (current.field !== field) return 'none'
  return current.dir === 'asc' ? 'ascending' : 'descending'
}

const collator = new Intl.Collator('uk', { numeric: true, sensitivity: 'base' })

function comparable(value) {
  if (value === null || value === undefined || value === '') return null
  if (value instanceof Date) return value.getTime()
  if (typeof value === 'number') return Number.isFinite(value) ? value : null
  if (typeof value === 'boolean') return value ? 1 : 0
  return value
}

/**
 * Сортування цілого списку в браузері (для списків, які сервер віддає повністю).
 * accessors: { поле: row => значення }. Порожні значення завжди в кінці,
 * однакові зберігають вихідний порядок.
 */
export function sortRows(rows, value, accessors, fallback = '') {
  const { field, dir } = parseSort(value, fallback)
  const get = accessors[field]
  if (!get || !Array.isArray(rows)) return rows || []
  const sign = dir === 'asc' ? 1 : -1
  return rows
    .map((row, index) => ({ row, index, key: comparable(get(row)) }))
    .sort((a, b) => {
      if (a.key === null || b.key === null) {
        if (a.key === b.key) return a.index - b.index
        return a.key === null ? 1 : -1
      }
      const diff = typeof a.key === 'string' || typeof b.key === 'string'
        ? collator.compare(String(a.key), String(b.key))
        : a.key - b.key
      return diff ? diff * sign : a.index - b.index
    })
    .map((item) => item.row)
}

export const time = (value) => {
  if (!value) return null
  const ms = Date.parse(value)
  return Number.isNaN(ms) ? null : ms
}
