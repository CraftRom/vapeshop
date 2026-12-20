// Воронка продажів без cookies: відвідування → товар → кошик → оформлення → замовлення.
// id — випадковий рядок вкладки в sessionStorage (зникає з вкладкою), сервер
// хешує його з датою й секретом. Кожен крок рахується раз на вкладку. Якщо
// браузер просить не відстежувати (Global Privacy Control / Do Not Track) —
// нічого не надсилається.

const ID_KEY = 'vapora.visit'
const SENT_KEY = 'vapora.funnel'
const STEPS = ['visit', 'view_item', 'add_to_cart', 'begin_checkout', 'purchase']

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

// Звідки прийшов відвідувач: utm_source або домен реферера, лише назва без шляху.
export function visitSource(href = location.href, referrer = document.referrer) {
  try {
    const utm = new URL(href).searchParams.get('utm_source')
    if (utm) return utm.toLowerCase().replace(/[^a-z0-9._-]/g, '').slice(0, 40)
    if (!referrer) return ''
    const host = new URL(referrer).hostname.replace(/^www\./, '')
    if (host === location.hostname.replace(/^www\./, '')) return ''
    for (const [name, test] of [['google', /(^|\.)google\./], ['bing', /(^|\.)bing\.com$/], ['telegram', /^(t\.me|web\.telegram\.org|telegram\.me)$/],
      ['instagram', /(^|\.)instagram\.com$/], ['facebook', /(^|\.)(facebook\.com|fb\.com)$/], ['tiktok', /(^|\.)tiktok\.com$/]]) {
      if (test.test(host)) return name
    }
    return host.slice(0, 40)
  } catch { return '' }
}

export function track(step) {
  if (!STEPS.includes(step) || optedOut()) return false
  const store = storage()
  if (!store) return false
  try {
    const sent = JSON.parse(store.getItem(SENT_KEY) || '[]')
    if (sent.includes(step)) return false
    const body = JSON.stringify({ step, visitor: visitor(store), source: step === 'visit' ? visitSource() : '' })
    store.setItem(SENT_KEY, JSON.stringify([...sent, step]))
    const blob = new Blob([body], { type: 'application/json' })
    if (!(navigator.sendBeacon && navigator.sendBeacon('/api/public/funnel', blob))) {
      fetch('/api/public/funnel', { method: 'POST', body, keepalive: true, credentials: 'omit', headers: { 'Content-Type': 'application/json' } }).catch(() => {})
    }
    return true
  } catch { return false }
}
