// Воронка Mini App тими самими кроками, що й на сайті (website/src/funnel.js):
// відкриття → товар → кошик → оформлення → замовлення, плюс назви полів, на яких
// покупець отримав помилку. Без Telegram id, cookies і вмісту полів: id — випадковий
// рядок вкладки в sessionStorage, сервер хешує його з датою й секретом. Кожна подія —
// раз на вкладку. «Не відстежувати» в браузері — нічого не надсилається.

const ID_KEY = 'vapora.visit'
const SENT_KEY = 'vapora.funnel'
export const FUNNEL_STEPS = ['visit', 'view_item', 'add_to_cart', 'begin_checkout', 'purchase']
// Поля форми Mini App → спільні з сайтом назви для звіту.
const FIELDS = { contact_surname: 'surname', contact_name: 'name', contact_phone: 'phone', city: 'city',
  address: 'address', street: 'street', house: 'house' }

function storage() {
  try { return window.sessionStorage } catch { return null }
}

function optedOut() {
  return navigator.globalPrivacyControl === true || navigator.doNotTrack === '1' || window.doNotTrack === '1'
}

function visitor(store) {
  let id = store.getItem(ID_KEY)
  if (!/^[A-Za-z0-9_-]{16,64}$/.test(id || '')) {
    const bytes = new Uint8Array(18)
    crypto.getRandomValues(bytes)
    id = btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '')
    store.setItem(ID_KEY, id)
  }
  return id
}

function send(key, payload) {
  if (optedOut()) return false
  const store = storage()
  if (!store) return false
  try {
    const sent = JSON.parse(store.getItem(SENT_KEY) || '[]')
    if (sent.includes(key)) return false
    const body = JSON.stringify({ ...payload, channel: 'miniapp', visitor: visitor(store) })
    store.setItem(SENT_KEY, JSON.stringify([...sent, key]))
    const blob = new Blob([body], { type: 'application/json' })
    if (!(navigator.sendBeacon && navigator.sendBeacon('/api/public/funnel', blob))) {
      fetch('/api/public/funnel', { method: 'POST', body, keepalive: true, credentials: 'omit', headers: { 'Content-Type': 'application/json' } }).catch(() => {})
    }
    return true
  } catch { return false }
}

/** source — лише для visit: джерело з attribution (utm, параметр запуску), латиниця. */
export function track(step, source = '') {
  if (!FUNNEL_STEPS.includes(step)) return false
  const clean = step === 'visit' ? String(source || '').toLowerCase().replace(/[^a-z0-9._-]/g, '').slice(0, 40) : ''
  return send(step, { step, source: clean })
}

/** Назви полів (id у формі) з помилкою під час оформлення: кожне — раз на вкладку. */
export function trackFieldErrors(ids) {
  return ids.map((id) => FIELDS[id]).filter(Boolean)
    .map((field) => send(`field_error:${field}`, { step: 'field_error', field }))
}
