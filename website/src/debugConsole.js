// Консоль Eruda для ручного тестування на телефонах (docs/QA_DEVICES_UA.md).
//
// Відкривається, лише коли (1) у панелі увімкнено «Консоль налагодження»
// (config.debug_console) і (2) тестувальник явно попросив її: ?eruda=1 в адресі
// або startapp=eruda у посиланні на Mini App. Прохання пам'ятається до кінця
// вкладки (sessionStorage), ?eruda=0 його знімає. Звичайний покупець консолі
// не бачить і не завантажує: файл (~150 кБ gzip) тягнеться лише тоді.
const KEY = 'vapora_eruda'

function storage() {
  try { return window.sessionStorage } catch { return null }
}

/** Чи просили консоль: адреса, параметр запуску Mini App або попередній запит у цій вкладці. */
export function debugConsoleRequested(search = window.location.search, startParam = '') {
  const store = storage()
  const asked = new URLSearchParams(search).get('eruda')
  if (asked === '0') { store?.removeItem(KEY); return false }
  if (asked === '1' || startParam === 'eruda') { store?.setItem(KEY, '1'); return true }
  return store?.getItem(KEY) === '1'
}

let loading = null

/** Завантажити й відкрити Eruda, якщо її дозволено й попрошено. Повертає, чи завантажується. */
export function startDebugConsole(enabled, { base = '/', startParam = '', search } = {}) {
  if (!enabled) { storage()?.removeItem(KEY); return false }
  if (!debugConsoleRequested(search, startParam)) return false
  if (loading) return true
  loading = new Promise((resolve, reject) => {
    const script = document.createElement('script')
    script.src = `${base}debug/eruda.js`
    script.async = true
    script.onload = () => {
      try { window.eruda?.init({ tool: ['console', 'network', 'elements', 'resources', 'info'], useShadowDom: true }) } catch {}
      resolve(true)
    }
    script.onerror = () => { loading = null; reject(new Error('eruda not loaded')) }
    document.head.appendChild(script)
  }).catch(() => false)
  return true
}
