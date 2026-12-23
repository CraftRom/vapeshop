// Тестові дані панелі для візуальних еталонів і знімків довідки: вигадані
// клієнти, замовлення, товари й звернення. Час зафіксований (NOW), щоб «Сьогодні»,
// «Чекає 25 хв» і дати не залежали від дня прогону.
export const NOW = new Date('2026-12-15T12:00:00+02:00')
const ago = (minutes) => new Date(NOW.getTime() - minutes * 60000).toISOString()
const day = (days, hour, minute = 0) => {
  const d = new Date(NOW); d.setDate(d.getDate() - days); d.setHours(hour, minute, 0, 0); return d.toISOString()
}

const names = ['Олена Коваль', 'Андрій Шевчук', 'Ірина Бондар', 'Максим Ткач', 'Наталія Мельник', 'Богдан Кравець', 'Софія Лисенко', 'Тарас Гнатюк']
const phone = (i) => `+38067${String(1112233 + i * 1111111).slice(0, 7)}`

export const customers = names.map((name, i) => ({
  id: i + 1, tg_id: i === 6 ? -(i + 1) : 500100 + i, username: i % 3 ? null : `user${i + 1}`, first_name: name.split(' ')[0],
  display_name: i === 6 ? name : null, email: i === 6 ? 'sofia@example.com' : null, google_connected: i === 6,
  phone: phone(i).slice(1), referral_code: `REF${String(i).padStart(4, '0')}`, orders_count: [5, 4, 3, 2, 1, 0, 1, 0][i],
  total_spent: String([3500, 2800, 2100, 1400, 700, 0, 650, 0][i]), bonus_balance: String([100, 75, 50, 25, 0, 0, 10, 0][i]),
  is_blocked: i === 7, created_at: day(40 - i * 3, 10), last_seen_at: day(i, 9), bot_reachable: true, referrals_count: 0,
}))
export const segments = { buyers: 6, repeat: 4, no_orders: 2, telegram: 7, website: 1, blocked: 1 }

const products = [
  ['Рідина Манго 30 мл', 1, 'Рідини', 240, 12], ['Рідина Кавун 30 мл', 1, 'Рідини', 240, 3], ['Рідина Ягоди 30 мл', 1, 'Рідини', 260, 0],
  ['Картридж XROS 0.8 Ω', 2, 'Картриджі', 180, 24], ['Картридж Vaporesso 0.6 Ω', 2, 'Картриджі', 190, 8],
  ['Під-система Classic', 3, 'Пристрої', 1250, 4], ['Подарунковий набір', null, null, 900, 2],
].map(([name, category_id, category_name, price, stock], i) => ({
  id: i + 1, name, sku: `ELF-${String(1000 + i)}-00000${i}-1`, category_id, category_name, subcategory_id: null, subcategory_name: null,
  price: String(price), old_price: null, stock, is_active: true, is_new: i === 0, is_sale: false, photo_url: null, photo_file_id: null,
  description: 'Опис товару для вітрини.', sort_order: i, created_at: day(30, 10), updated_at: day(2, 10),
}))

const line = (name, price, qty) => ({ name, price: String(price), qty, product_id: 1 })
const order = (id, days, hour, minute, name, total, items, extra = {}) => ({
  id, user_id: 1, status: 'new', subtotal: String(total), discount: '0', bonus_used: '0', total: String(total), payment_method: 'cod',
  contact_name: name, contact_phone: phone(id), delivery_city: 'Київ', delivery_address: 'Відділення №12', delivery_method: 'warehouse',
  comment: null, admin_note: null, tracking_number: null, crm_state: '', business_state: 'pending', created_at: day(days, hour, minute),
  items, user: { id: 1, tg_id: 500100, first_name: name.split(' ')[0] }, attribution: { source: id % 2 ? 'telegram_miniapp' : 'website' },
  unread_count: 0, can_chat: true, ...extra,
})
export const orders = [
  order(128, 0, 11, 40, 'Олена Коваль', 720, [line('Рідина Манго 30 мл', 240, 3)]),
  order(127, 0, 10, 5, 'Андрій Шевчук', 1430, [line('Під-система Classic', 1250, 1), line('Картридж XROS 0.8 Ω', 180, 1)]),
  order(126, 0, 9, 12, 'Ірина Бондар', 380, [line('Картридж Vaporesso 0.6 Ω', 190, 2)], { status: 'accepted' }),
  order(125, 1, 18, 30, 'Максим Ткач', 480, [line('Рідина Кавун 30 мл', 240, 2)], { status: 'shipped', tracking_number: '20450000000001' }),
  order(124, 1, 13, 0, 'Наталія Мельник', 900, [line('Подарунковий набір', 900, 1)], { status: 'done', business_state: 'completed' }),
  order(123, 3, 16, 45, 'Богдан Кравець', 260, [line('Рідина Ягоди 30 мл', 260, 1)], { status: 'cancelled' }),
]

export const threads = [
  { id: 41, user_id: 2, status: 'open', created_at: ago(400), updated_at: ago(290), last_message_at: ago(290), unread_count: 2, waiting_since: ago(300),
    user: customers[1] },
  { id: 40, user_id: 3, status: 'open', created_at: ago(95), updated_at: ago(70), last_message_at: ago(70), unread_count: 1, waiting_since: ago(75),
    user: customers[2] },
  { id: 39, user_id: 1, status: 'open', created_at: ago(60), updated_at: ago(20), last_message_at: ago(20), unread_count: 0, waiting_since: null,
    user: customers[0] },
  { id: 38, user_id: 4, status: 'closed', created_at: day(2, 10), updated_at: day(2, 12), last_message_at: day(2, 12), closed_at: day(2, 12),
    closed_by: 'operator', closed_by_name: 'Марина', close_reason: 'Питання вирішено', unread_count: 0, waiting_since: null, user: customers[3] },
]
const messages = {
  41: [['in', 'Добрий день! Чи буде знову рідина з ягодами?', 300], ['in', 'І чи можна оплатити при отриманні?', 290]],
  40: [['in', 'Підкажіть, який картридж підходить до Classic?', 75]],
  39: [['in', 'Коли буде відправка?', 60], ['out', 'Сьогодні до 18:00 — ТТН надішлемо в чат.', 20]],
  38: [['in', 'Не приходить код', 2900], ['out', 'Надіслали ще раз, перевірте.', 2880]],
}

export const operations = {
  generated_at: NOW.toISOString(), orders: { new: 2, open: 3, without_tracking: 1 }, channels: { miniapp: 2, bot: 0, unknown: 1 },
  stock: { available: 6, low: 2, out: 1, unpriced: 0, missing_photos: 7 }, low_stock_threshold: 3,
  queue: orders.slice(0, 2).reverse().map((o) => ({ id: o.id, name: o.contact_name, phone: o.contact_phone, total: o.total, status: o.status, created_at: o.created_at, attribution: o.attribution })),
  products: products.filter((p) => p.stock > 0 && p.stock <= 4).map((p) => ({ id: p.id, name: p.name, stock: p.stock, price: p.price })),
  attention: { support_awaiting: 2, support_oldest: ago(300), reviews_pending: 1 },
}

const page = (items, extra = {}) => ({ items, total: items.length, limit: 50, offset: 0, has_more: false, ...extra })

// Відповідь на запит панелі. undefined — шлях не описаний (скрипт про це скаже).
export function api(path, query) {
  if (path === '/api/auth/session') return { role: 'admin', name: 'Адміністратор', login: 'admin', csrf_token: 'qa' }
  if (path === '/api/orders/operations') return operations
  if (path === '/api/orders') {
    const sort = query.get('sort')
    const rows = sort === 'total-desc' ? [...orders].sort((a, b) => b.total - a.total) : orders
    return query.get('paginated') ? page(rows) : rows
  }
  if (path === '/api/customers') {
    const segment = query.get('segment')
    const rows = segment === 'repeat' ? customers.filter((c) => c.orders_count >= 2) : customers
    return page(rows, { segments })
  }
  if (path === '/api/products' || path === '/api/catalog/products') {
    const rows = query.get('sort') === 'category-asc'
      ? [...products].sort((a, b) => (a.category_id ?? 99) - (b.category_id ?? 99) || a.id - b.id) : products
    return query.get('paginated') ? page(rows) : rows
  }
  if (path === '/api/support') {
    const status = query.get('status') || 'open'
    return status === 'all' ? threads : threads.filter((t) => t.status === status)
  }
  if (path === '/api/support/stats') return { awaiting: 2, open: 3, closed: 1, total: 4, clients: 4, unread: 3 }
  const thread = /^\/api\/support\/(\d+)$/.exec(path)
  if (thread) return threads.find((t) => t.id === Number(thread[1]))
  const log = /^\/api\/support\/(\d+)\/messages$/.exec(path)
  if (log) return (messages[log[1]] || []).map(([direction, text, minutes], i) => ({
    id: Number(log[1]) * 100 + i, thread_id: Number(log[1]), direction, text, author: direction === 'out' ? 'Марина' : '', is_read: true,
    created_at: ago(minutes), file_kind: null,
  }))
  if (path === '/api/stats/badges') return { orders_new: 2, support_unread: 3 }
  if (path === '/api/orders/unread/counts') return {}
  if (path === '/api/orders/salesdrive-statuses') return { statuses: [] }
  if (path === '/api/catalog/categories') return categories
  if (path === '/api/catalog/subcategories') return []
  if (path === '/api/catalog/products/quality') return { attention: 0 }
  if (path === '/api/catalog/sku-audit') return { invalid: 0, items: [] }
  return undefined
}

const categories = [['Рідини', 'ridyny'], ['Картриджі', 'kartrydzhi'], ['Пристрої', 'prystroi']]
  .map(([name, slug], i) => ({ id: i + 1, name, slug, sort_order: i, description: '', is_active: true }))
