/* Групування рядків усередині сторінки списку.
 *
 * Сервер уже віддає рядки в потрібному порядку; тут лише ріжемо їх на
 * послідовні групи з однаковим ключем. Порядок не змінюється, а сусідні
 * сторінки можуть продовжувати ту саму групу.
 */

/** Послідовні групи: [{ key, label, items }]. */
export function groupConsecutive(rows, keyOf, labelOf = (key) => key) {
  const groups = []
  for (const row of rows || []) {
    const key = keyOf(row)
    const last = groups[groups.length - 1]
    if (last && last.key === key) last.items.push(row)
    else groups.push({ key, label: labelOf(key, row), items: [row] })
  }
  return groups
}

const pad = (value) => String(value).padStart(2, '0')

/** Календарний день у часовому поясі браузера: «2026-12-23». */
export function localDay(value) {
  const date = value instanceof Date ? value : new Date(value)
  if (Number.isNaN(date.getTime())) return ''
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

const MONTHS = ['січня', 'лютого', 'березня', 'квітня', 'травня', 'червня', 'липня', 'серпня', 'вересня', 'жовтня', 'листопада', 'грудня']
const WEEKDAYS = ['неділя', 'понеділок', 'вівторок', 'середа', 'четвер', 'пʼятниця', 'субота']

/** «Сьогодні», «Вчора», «Понеділок, 21 грудня» або «21 грудня 2025» для інших років. */
export function dayLabel(key, now = new Date()) {
  if (!key) return 'Без дати'
  const [year, month, day] = key.split('-').map(Number)
  const date = new Date(year, month - 1, day)
  const today = localDay(now)
  const yesterday = localDay(new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1))
  if (key === today) return 'Сьогодні'
  if (key === yesterday) return 'Вчора'
  const base = `${day} ${MONTHS[month - 1]}`
  if (year !== now.getFullYear()) return `${base} ${year}`
  const weekday = WEEKDAYS[date.getDay()]
  return `${weekday[0].toUpperCase()}${weekday.slice(1)}, ${base}`
}

/** Замовлення за днями створення. */
export const groupByDay = (rows, now = new Date()) =>
  groupConsecutive(rows, (row) => localDay(row.created_at), (key) => dayLabel(key, now))

/** 1 замовлення, 2 замовлення, 5 замовлень: plural(n, ['товар', 'товари', 'товарів']). */
export function plural(count, [one, few, many]) {
  const mod10 = count % 10, mod100 = count % 100
  if (mod10 === 1 && mod100 !== 11) return one
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few
  return many
}
