// Помилки JS із браузерів покупців → журнал вітрини (/api/public/client-log),
// той самий, куди пише Mini App. Без бібліотек і сторонніх сервісів.
//
// Що НЕ надсилаємо: адреси з query (там бувають телефони, промокоди), тексти форм,
// cookie. Лише назву й текст помилки, файл/рядок нашого скрипта й шлях сторінки.
const ENDPOINT = '/api/public/client-log'
const MAX_PER_PAGE = 10
const SESSION_KEY = 'vapora.log-session'
let sent = 0
const seen = new Set()

const release = () => (typeof __VAPORA_SITE_RELEASE__ === 'string' ? __VAPORA_SITE_RELEASE__ : '').slice(0, 32)

function sessionId() {
  try {
    let id = sessionStorage.getItem(SESSION_KEY)
    if (!id) {
      id = globalThis.crypto?.randomUUID?.() || Date.now().toString(36) + Math.random().toString(36).slice(2, 10)
      sessionStorage.setItem(SESSION_KEY, id)
    }
    return id
  } catch { return '' }
}

/** Лише файли з нашого домену: помилки розширень браузера й чужих скриптів — не наші. */
function ownFile(value) {
  if (!value) return ''
  try {
    const url = new URL(value, location.href)
    return url.origin === location.origin ? url.pathname.slice(0, 160) : null
  } catch { return null }
}

export function reportError(event, { message = '', name = '', file = '', line = 0, column = 0, level = 'error', ...details } = {}) {
  if (sent >= MAX_PER_PAGE) return
  const key = `${event}|${name}|${message}|${file}|${line}`
  if (seen.has(key)) return
  seen.add(key)
  sent += 1
  const safe = {}
  for (const [k, v] of Object.entries(details).slice(0, 10)) {
    if (['string', 'number', 'boolean'].includes(typeof v)) safe[k.slice(0, 64)] = typeof v === 'string' ? v.slice(0, 250) : v
  }
  const body = JSON.stringify({
    event, level, message: String(message || event).slice(0, 500), error_name: String(name || '').slice(0, 80),
    session_id: sessionId(), app_version: release(), path: location.pathname.slice(0, 160),
    origin: location.origin.slice(0, 160), online: navigator.onLine !== false,
    visibility: (document.visibilityState || '').slice(0, 24),
    details: { ...safe, ...(file ? { file } : {}), ...(line ? { line } : {}), ...(column ? { column } : {}) },
  })
  try {
    // sendBeacon переживає закриття вкладки; якщо його немає чи він відмовив — fetch keepalive.
    const blob = new Blob([body], { type: 'application/json' })
    if (!navigator.sendBeacon?.(ENDPOINT, blob)) {
      fetch(ENDPOINT, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body, keepalive: true, credentials: 'omit' }).catch(() => {})
    }
  } catch { /* журнал ніколи не ламає сам магазин */ }
}

// Для відхиленого Promise браузер не дає filename. Беремо лише координати
// зібраного скрипта сайту. Сам стек, параметри URL і чужі адреси не надсилаємо.
function rejectionLocation(reason) {
  if (typeof reason?.stack !== 'string') return {}
  for (const frame of reason.stack.slice(0, 4096).split('\n').slice(0, 12)) {
    const match = frame.match(/(?:^|[ @(])(https?:\/\/[^\s()]+):(\d+):(\d+)\)?\s*$/)
    if (!match) continue
    const file = ownFile(match[1])
    if (file && /^\/assets\/[\w.-]+\.js$/.test(file)) {
      return { file, line: Number(match[2]), column: Number(match[3]) }
    }
  }
  return {}
}

export function registerErrorReporting() {
  window.addEventListener('error', (event) => {
    // Помилка завантаження ресурсу (<img>, <script>) теж приходить як error, але без message.
    if (!event.message) return
    const file = ownFile(event.filename)
    // «Script error.» без файла — чужий cross-origin скрипт або розширення; null — чужий файл.
    if (file === null || (event.message === 'Script error.' && !event.filename)) return
    reportError('site.runtime.error', { message: event.message, name: event.error?.name, file, line: event.lineno, column: event.colno })
  })
  window.addEventListener('unhandledrejection', (event) => {
    const reason = event.reason
    // Відмови fetch через офлайн чи переривання навігації — не помилки коду.
    if (reason?.name === 'AbortError' || (reason?.name === 'TypeError' && navigator.onLine === false)) return
    reportError('site.runtime.unhandled_rejection', { message: reason?.message || String(reason ?? ''), name: reason?.name, ...rejectionLocation(reason) })
  })
}
