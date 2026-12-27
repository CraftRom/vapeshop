import { clearChatDrafts, suspendChatDrafts, activateChatDrafts } from './components/chatDrafts'

const BASE = import.meta.env.VITE_API_URL || '/api'

export const apiBase = BASE
const TOKEN_KEY = 'shop_dashboard_token'

const SESSION_KEY = 'shop_dashboard_session'

// Authentication lives in an HttpOnly cookie. This marker only controls UI routing.
let sessionRevision = 0
let restoring = null
let authenticated = false
let csrfToken = ''
export const getToken = () => authenticated
const resetSession = () => {
  sessionRevision += 1
  restoring = null
  authenticated = false
  csrfToken = ''
  for (const storage of [sessionStorage, localStorage]) {
    storage.removeItem(TOKEN_KEY)
    storage.removeItem(SESSION_KEY)
  }
}
export const clearToken = () => { clearChatDrafts(); resetSession() }
export const setSession = (data) => {
  sessionRevision += 1
  restoring = null
  activateChatDrafts(data.draft_scope)
  authenticated = true
  csrfToken = data.csrf_token || ''
  sessionStorage.setItem(SESSION_KEY, JSON.stringify({ role: data.role, name: data.name }))
  sessionStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(SESSION_KEY)
}
export const getSession = () => {
  try { return JSON.parse(sessionStorage.getItem(SESSION_KEY)) || { role: 'operator', name: '' } }
  catch { return { role: 'operator', name: '' } }
}
export async function restoreSession() {
  if (restoring) return restoring
  suspendChatDrafts()
  resetSession()
  const pending = readSession(sessionRevision)
  restoring = pending
  try {
    return await pending
  } finally {
    if (restoring === pending) restoring = null
  }
}

async function readSession(revision) {
  const response = await fetch(`${BASE}/auth/session`, { credentials: 'include', cache: 'no-store', signal: AbortSignal.timeout(20000), headers: { 'X-Dashboard-Request': '1' } })
  if (revision !== sessionRevision) return authenticated
  if (response.status === 401) { clearToken(); return false }
  if (!response.ok) throw new Error('Не вдалося перевірити сесію. Спробуйте ще раз.')
  const data = await response.json()
  if (revision !== sessionRevision) return authenticated
  setSession(data)
  return true
}

// Адміністратор магазину або системний: обидва керують каталогом,
// промокодами й обліковими записами.
export const isAdmin = () => ['admin', 'shop_admin'].includes(getSession().role)

// Лише власник .env. Тільки він налаштовує Telegram-групу, бота, Mini App,
// розсилки, тихі години й бекапи — тобто те, помилка в чому кладе не
// окремий відділ роботи, а весь магазин.
export const isSysadmin = () => getSession().role === 'admin'

// Запізнілий 401 старого запиту не може завершити нову сесію.
function sessionExpired(revision) {
  if (revision === sessionRevision) {
    clearToken()
    window.location.href = '/login'
  }
  throw new ApiError('Сесія завершилась', 401)
}

class ApiError extends Error {
  constructor(message, status) {
    super(message)
    this.status = status
  }
}

const REQUEST_TIMEOUT_MS = 20000

/** Єдина transport-функція панелі.
 *
 * До цього JSON-запити, вкладення, бекапи й файли мали чотири різні
 * fetch-реалізації: частина не обробляла 401, жодна не мала timeout. При
 * завислому nginx кнопка могла лишитись у стані «Завантаження…» назавжди.
 */
export async function authorizedFetch(url, options = {}, timeoutMs = REQUEST_TIMEOUT_MS) {
  const revision = sessionRevision
  const controller = new AbortController()
  const timer = setTimeout(() => controller.abort(), timeoutMs)
  const headers = new Headers(options.headers || {})
  headers.set('X-Dashboard-Request', '1')
  if (!['GET', 'HEAD', 'OPTIONS'].includes((options.method || 'GET').toUpperCase()) && csrfToken) headers.set('X-CSRF-Token', csrfToken)

  try {
    const response = await fetch(url, { ...options, credentials: 'include', cache: 'no-store', headers, signal: controller.signal })
    if (response.status === 401 && !String(url).includes('/auth/browser-login')) {
      sessionExpired(revision)
    }
    return response
  } catch (err) {
    if (err?.name === 'AbortError') {
      throw new ApiError('Сервер не відповідає. Спробуйте ще раз.', 0)
    }
    throw err
  } finally {
    clearTimeout(timer)
  }
}

export async function consumeOrderEvents(onOrder, signal, onSupport = () => {}) {
  const revision = sessionRevision
  const token = getToken()
  if (!token) throw new ApiError('Сесія завершилась', 401)
  const url = new URL(`${BASE}/realtime/orders`, window.location.origin)
  const response = await fetch(url, {
    headers: { Accept: 'text/event-stream', 'X-Dashboard-Request': '1' },
    credentials: 'include',
    cache: 'no-store',
    signal,
  })
  if (response.status === 401) sessionExpired(revision)
  if (!response.ok || !response.body) throw new ApiError(`Realtime HTTP ${response.status}`, response.status)

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (!signal?.aborted) {
    const { value, done } = await reader.read()
    if (done) return
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
    let boundary = buffer.indexOf('\n\n')
    while (boundary >= 0) {
      const raw = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      boundary = buffer.indexOf('\n\n')
      let event = 'message'
      const data = []
      for (const line of raw.split('\n')) {
        if (line.startsWith('event:')) event = line.slice(6).trim()
        if (line.startsWith('data:')) data.push(line.slice(5).trimStart())
      }
      if (!['order', 'support'].includes(event) || !data.length) continue
      try {
        const payload = JSON.parse(data.join('\n'))
        if (event === 'support' && Number.isSafeInteger(payload.threadId) && payload.threadId > 0) onSupport(payload)
        else if (event === 'order' && Number.isSafeInteger(payload.orderId) && payload.orderId > 0) onOrder(payload)
      } catch { /* malformed live frame: skip */ }
    }
  }
}

async function uploadChatPdf(path, file) {
  if (!file || !(file.type === 'application/pdf' || file.type === 'application/x-pdf' || /\.pdf$/i.test(file.name))) {
    throw new Error('Оберіть PDF-документ')
  }
  if (file.size > 15 * 1024 * 1024) throw new Error('PDF має бути до 15 МБ')
  const body = new FormData()
  body.append('file', file)
  // Browser sets multipart boundary; authorizedFetch adds cookies + CSRF.
  const response = await authorizedFetch(new URL(`${BASE}${path}`, window.location.origin), { method: 'POST', body }, 120000)
  if (!response.ok) {
    let detail = `Не вдалося надіслати PDF (HTTP ${response.status})`
    try { detail = (await response.json()).detail || detail } catch { /* network or proxy body */ }
    throw new Error(typeof detail === 'string' ? detail : 'Помилка завантаження PDF')
  }
  return response.json()
}

// Параметри відбору журналу — однакові для екрана й для файлу.
function logParams({
  level, event, search, severity, limit, since, until, requestId, full,
}) {
  const params = new URLSearchParams()
  if (full) {
    params.set('full', '1')
    return params
  }
  params.set('limit', String(limit || 200))
  if (level) params.set('level', level)
  if (event) params.set('event', event)
  if (search) params.set('search', search)
  if (severity) params.set('severity', severity)
  if (since) params.set('since', since)
  if (until) params.set('until', until)
  if (requestId) params.set('requestId', requestId)
  return params
}

// Файл від сервера через fetch із токеном і тимчасове посилання.
async function saveFile(path, fallbackName) {
  const response = await authorizedFetch(`${BASE}${path}`, {}, 300000)
  if (!response.ok) {
    let message = `Не вдалося скачати: ${response.status}`
    try {
      const body = await response.json()
      if (body?.detail) message = String(body.detail)
    } catch {
      // Тіло не JSON — лишаємо код відповіді
    }
    throw new Error(message)
  }
  const disposition = response.headers.get('content-disposition') || ''
  const name = disposition.match(/filename="?([^";]+)"?/)?.[1] || fallbackName
  const blob = await response.blob()
  const url = URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = name
  link.click()
  setTimeout(() => URL.revokeObjectURL(url), 30000)
}

async function request(path, { method = 'GET', body, params } = {}) {
  const url = new URL(`${BASE}${path}`, window.location.origin)
  if (params) {
    Object.entries(params).forEach(([k, v]) => {
      if (v !== undefined && v !== null && v !== '') url.searchParams.set(k, v)
    })
  }

  const response = await authorizedFetch(url, {
    method,
    headers: { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
  })

  if (!response.ok) {
    let detail = ''
    try {
      const data = await response.json()
      if (typeof data.detail === 'string') {
        detail = data.detail
      } else if (Array.isArray(data.detail)) {
        // FastAPI віддає помилки валідації масивом обʼєктів. Без розбору
        // менеджер бачив би «Помилка 422» і не знав, яке поле виправляти.
        detail = data.detail
          .map((item) => {
            const field = (item.loc || []).filter((p) => p !== 'body').join(' → ')
            return field ? `${field}: ${item.msg}` : item.msg
          })
          .filter(Boolean)
          .join('; ')
      }
    } catch { /* тіло не JSON */ }

    if (!detail) {
      // Без цього збій сервера виглядав би як помилка в даних форми.
      if (response.status >= 500) {
        detail = `Сервер відповів помилкою ${response.status}. Перевірте логи: docker compose logs api`
      } else if (response.status === 404) {
        // Найчастіша причина — панель і API розгорнуті окремо, а VITE_API_URL
        // не задано, тож запит пішов на власний домен, де функцій немає.
        detail =
          `API не відповів за адресою ${url.pathname}. ` +
          `Панель звертається до ${BASE}. Якщо бекенд на іншому домені — ` +
          `задайте VITE_API_URL і перезберіть панель.`
      } else {
        detail = `Помилка ${response.status}`
      }
    }
    throw new ApiError(detail, response.status)
  }

  if (response.status === 204) return null
  return response.json()
}


async function upload(path, formData) {
  const response = await authorizedFetch(
    new URL(`${BASE}${path}`, window.location.origin),
    { method: 'POST', body: formData },
    120000,
  )
  if (!response.ok) { let d; try { d=(await response.json()).detail } catch {} throw new ApiError(typeof d === 'string' ? d : `Помилка ${response.status}`, response.status) }
  return response.json()
}
async function download(path, filename, params) {
  const url = new URL(`${BASE}${path}`, window.location.origin)
  for (const [key, value] of Object.entries(params || {})) {
    if (value !== undefined && value !== null && value !== '') url.searchParams.set(key, value)
  }
  const response = await authorizedFetch(url, {}, 120000)
  if (!response.ok) { let d; try { d=(await response.json()).detail } catch {} throw new ApiError(typeof d === 'string' ? d : `Помилка ${response.status}`, response.status) }
  // Назва з відповіді сервера (з датою), якщо вона є.
  const named = /filename="([^"]+)"/.exec(response.headers.get('content-disposition') || '')?.[1]
  const blob=await response.blob(); const link=URL.createObjectURL(blob); const a=document.createElement('a'); a.href=link; a.download=named || filename; document.body.appendChild(a); a.click(); a.remove()
  // Firefox ще читає blob після click(): звільняємо трохи пізніше.
  setTimeout(() => URL.revokeObjectURL(link), 10000)
}

export const api = {
  health: () => request('/health'),


  login: (login, password) => request('/auth/browser-login', { method: 'POST', body: { login, password } }),

  logout: () => request('/auth/logout', { method: 'POST' }),

  stats: {
    closedPeriods: () => request('/stats/closed-periods'),
    closedPeriod: (month) => request(`/stats/closed-periods/${encodeURIComponent(month)}`),
    closePeriod: (month) => request('/stats/closed-periods', { method: 'POST', body: { month } }),
    report: (params) => request('/stats/report', { params }),
    months: () => request('/stats/months'),
    orderSources: (params) => request('/stats/order-sources', { params }),
    spend: (params) => request('/stats/spend', { params }),
    saveSpend: (body) => request('/stats/spend', { method: 'PUT', body }),
    removeSpend: (id) => request(`/stats/spend/${id}`, { method: 'DELETE' }),
    badges: () => request('/stats/badges'),
    // period — календарний ключ, а не «N * 24 годин». Так «Сьогодні»
    // починається опівночі в часовій зоні магазину, а «Цей місяць» — 1 числа.
    byOperator: (period = 'month') => request('/stats/by-operator', { params: { period } }),
    summary: (period = 'month') => request('/stats/summary', { params: { period } }),
    series: (period = 'month') => request('/stats/series', { params: { period } }),
    topProducts: (period = 'month') => request('/stats/top-products', { params: { period } }),
    breakdown: (period = 'month') => request('/stats/status-breakdown', { params: { period } }),
    insights: (period = 'month') => request('/stats/insights', { params: { period } }),
  },

  categories: {
    list: () => request('/catalog/categories'),
    create: (data) => request('/catalog/categories', { method: 'POST', body: data }),
    update: (id, data) => request(`/catalog/categories/${id}`, { method: 'PUT', body: data }),
    remove: (id) => request(`/catalog/categories/${id}`, { method: 'DELETE' }),
    purge: (id) => request(`/catalog/categories/${id}/purge`, { method: 'DELETE' }),
  },

  subcategories: {
    list: () => request('/catalog/subcategories'),
    create: (data) => request('/catalog/subcategories', { method: 'POST', body: data }),
    update: (id, data) => request(`/catalog/subcategories/${id}`, { method: 'PUT', body: data }),
    remove: (id) => request(`/catalog/subcategories/${id}`, { method: 'DELETE' }),
    purge: (id) => request(`/catalog/subcategories/${id}/purge`, { method: 'DELETE' }),
  },

  products: {
    photo: async (id) => {
      const response = await authorizedFetch(new URL(`${BASE}/catalog/products/${id}/photo`, window.location.origin))
      if (!response.ok) throw new ApiError('Не вдалося завантажити фото товару', response.status)
      return URL.createObjectURL(await response.blob())
    },
    get: (id) => request(`/catalog/products/${id}`),
    patch: (id, data) => request(`/catalog/products/${id}`, { method: 'PATCH', body: data }),
    list: (params) => request('/catalog/products', { params }),
    create: (data) => request('/catalog/products', { method: 'POST', body: data }),
    quality: () => request('/catalog/products/quality'),
    skuAudit: () => request('/catalog/sku-audit'),
    skuFix: () => request('/catalog/sku-audit/fix', { method: 'POST' }),
    update: (id, data) => request(`/catalog/products/${id}`, { method: 'PUT', body: data }),
    setStock: (id, stock) => request(`/catalog/products/${id}/stock`, { method: 'PATCH', body: { stock } }),
    adjustStock: (id, delta) => request(`/catalog/products/${id}/stock-delta`, { method: 'PATCH', body: { delta } }),
    remove: (id) => request(`/catalog/products/${id}`, { method: 'DELETE' }),
    purge: (id) => request(`/catalog/products/${id}/purge`, { method: 'DELETE' }),
    importXlsx: (form) => upload('/catalog/product-transfer/import', form),
    importStatus: (id) => request(`/catalog/product-transfer/import/${encodeURIComponent(id)}`),
    exportXlsx: () => download('/catalog/product-transfer/export', 'elfar-products.xlsx'),
  },

  orders: {
    operations: () => request('/orders/operations'),
    list: (params) => request('/orders', { params }),
    exportCsv: (params) => download('/orders/export.csv', `orders_${new Date().toLocaleDateString('sv-SE')}.csv`, params),
    get: (id) => request(`/orders/${id}`),
    patch: (id, data) => request(`/orders/${id}`, { method: 'PATCH', body: data }),
    messages: (id, markRead = false, afterId = null, beforeId = null, limit = null) =>
      request(`/orders/${id}/messages`, {
        params: {
          mark_read: markRead || undefined,
          after_id: afterId === null || afterId === undefined ? undefined : afterId,
          before_id: beforeId === null || beforeId === undefined ? undefined : beforeId,
          limit: limit || undefined,
        },
      }),
    markMessagesRead: (id, messageIds) => request(`/orders/${id}/messages/read`, { method: 'POST', body: { message_ids: messageIds } }),
    sendMessage: (id, text) =>
      request(`/orders/${id}/messages`, { method: 'POST', body: { text } }),
    sendPdf: (id, file) => uploadChatPdf(`/orders/${id}/messages/pdf`, file),
    unread: () => request('/orders/unread/counts'),
    // Накладна й CRM — ті самі поля замовлення, звідки б не прийшла зміна
    waybillReadiness: (id) => request(`/orders/${id}/waybill/readiness`),
    createWaybill: (id) => request(`/orders/${id}/waybill`, { method: 'POST' }),
    deleteWaybill: (id) => request(`/orders/${id}/waybill`, { method: 'DELETE' }),
    // PDF тягне сервер: адреса кабінету Нової пошти містить ключ API
    waybillLabelUrl: (id) => `${BASE}/orders/${id}/waybill/label`,
    crmSync: (id) => request(`/orders/${id}/crm-sync`, { method: 'POST' }),
    // Робочий довідник доступний всім staff і читається напряму з CRM.
    salesdriveStatuses: () => request('/orders/salesdrive-statuses'),
    // Назву статусу браузер не надсилає: backend сам звіряє ID з SalesDrive.
    salesdriveStatus: (id, statusId) => request(`/orders/${id}/salesdrive-status`, { method: 'PATCH', body: { status_id: String(statusId) } }),
    salesdriveUpdate: (id, body) => request(`/orders/${id}/salesdrive`, { method: 'PATCH', body }),
    salesdriveRefresh: (id, force = false) => request(`/orders/${id}/salesdrive-refresh`, { method: 'POST', params: { force: force || undefined } }),
    // Вкладення тягнеться через бекенд, а не напряму з Telegram:
    // пряме посилання містило б токен бота у відкритому вигляді
    fileUrl: (orderId, messageId) => `${BASE}/orders/${orderId}/files/${messageId}`,
  },

  notifications: {
    list: (limit = 60) => request('/notifications', { params: { limit } }),
    poll: (afterId, limit = 60) => request('/notifications/poll', {
      params: { after_id: afterId === null || afterId === undefined ? undefined : afterId, limit },
    }),
    read: (id) => request(`/notifications/${id}/read`, { method: 'POST' }),
    readAll: () => request('/notifications/read-all', { method: 'POST' }),
  },

  support: {
    list: (status = 'open') => request('/support', { params: { status } }),
    stats: () => request('/support/stats'),
    get: (id) => request(`/support/${id}`),
    messages: (id, markRead = false, afterId = null, beforeId = null, limit = 200) =>
      request(`/support/${id}/messages`, { params: { mark_read: markRead || undefined, after_id: afterId, before_id: beforeId, limit } }),
    markMessagesRead: (id, messageIds) => request(`/support/${id}/messages/read`, { method: 'POST', body: { message_ids: messageIds } }),
    send: (id, text) =>
      request(`/support/${id}/messages`, { method: 'POST', body: { text } }),
    sendPdf: (id, file) => uploadChatPdf(`/support/${id}/messages/pdf`, file),
    setStatus: (id, status) =>
      request(`/support/${id}`, { method: 'PATCH', body: { status } }),
    remove: (id) => request(`/support/${id}`, { method: 'DELETE' }),
    unread: () => request('/support/unread/count'),
    fileUrl: (threadId, messageId) => `${BASE}/support/${threadId}/files/${messageId}`,
  },

  customers: {
    list: (params) => request('/customers', { params }),
    exportCsv: (params) => download('/customers/export.csv', `customers_${new Date().toLocaleDateString('sv-SE')}.csv`, params),
    bulk: (data) => request('/customers/bulk', { method: 'POST', body: data }),
    patch: (id, data) => request(`/customers/${id}`, { method: 'PATCH', body: data }),
    orders: (id, params) => request(`/customers/${id}/orders`, { params }),
    get: (id) => request(`/customers/${id}`),
    summary: (id) => request(`/customers/${id}/summary`),
    identity: (id) => request(`/customers/${id}/identity`),
    wishlists: (id) => request(`/customers/${id}/wishlists`),
  },

  shipping: {
    list: () => request('/promos/shipping'),
    create: body => request('/promos/shipping', { method: 'POST', body }),
    edit: (id, body) => request(`/promos/shipping/${id}/terms`, { method: 'PUT', body }),
    toggle: ({ id, revision }, enabled, now = false) =>
      request(`/promos/shipping/${id}?enabled=${enabled}&start_now=${now}&revision=${revision}`, { method: 'PUT' }),
    archive: ({ id, revision }, archived) =>
      request(`/promos/shipping/${id}/archive?archived=${archived}&revision=${revision}`, { method: 'PUT' }),
  },
  promos: {
    list: () => request('/promos'),
    create: (data) => request('/promos', { method: 'POST', body: data }),
    update: (id, data) => request(`/promos/${id}`, { method: 'PUT', body: data }),
    remove: (id) => request(`/promos/${id}`, { method: 'DELETE' }),
    purge: (id) => request(`/promos/${id}/purge`, { method: 'DELETE' }),
  },

  ordersAdmin: {
    remove: (id) => request(`/orders/${id}`, { method: 'DELETE' }),
    purge: () => request('/orders?confirm=DELETE%20ALL', { method: 'DELETE' }),
  },

  backups: {
    list: () => request('/backups'),
    create: (clientKey) => request('/backups/jobs', { method: 'POST', body: {client_key: clientKey} }),
    jobs: () => request('/backups/jobs'),
    remove: (name) => request(`/backups/${encodeURIComponent(name)}`, { method: 'DELETE' }),

    // Скачування йде через fetch, а не звичайним посиланням: файл віддається
    // лише з токеном, а тег <a> заголовків не надсилає. Тому забираємо
    // тіло в blob і віддаємо його браузеру вже локальним посиланням.
    download: async (name) => {
      const response = await authorizedFetch(
        `${BASE}/backups/${encodeURIComponent(name)}/download`, {}, 120000,
      )
      if (!response.ok) throw new Error(`Не вдалося скачати: ${response.status}`)
      const blob = await response.blob()
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      link.href = url
      link.download = name
      link.click()
      // Звільняємо памʼять: blob живе, доки на нього є посилання, а дамп
      // може важити сотні мегабайтів.
      setTimeout(() => URL.revokeObjectURL(url), 30000)
    },

    upload: async (file) => {
      const body = new FormData()
      body.append('file', file)
      const response = await authorizedFetch(
        `${BASE}/backups/upload`, { method: 'POST', body }, 300000,
      )
      if (!response.ok) {
        let message = `Помилка ${response.status}`
        try { message = (await response.json()).detail || message } catch { /* не JSON */ }
        throw new Error(message)
      }
      return response.json()
    },

    restore: async (name, confirm) => {
      const body = new FormData()
      body.append('confirm', confirm)
      const response = await authorizedFetch(
        `${BASE}/backups/${encodeURIComponent(name)}/restore`, { method: 'POST', body }, 120000,
      )
      if (!response.ok) {
        let message = `Помилка ${response.status}`
        try { message = (await response.json()).detail || message } catch { /* не JSON */ }
        throw new Error(message)
      }
      return response.json()
    },
  },

  seo: {
    audit: () => request('/seo/audit'),
  },

  storefront: {
    reviews: (params) => request('/storefront/reviews', { params }),
    moderate: (id, body) => request(`/storefront/reviews/${id}`, { method: 'PATCH', body }),
    removeReview: (id) => request(`/storefront/reviews/${id}`, { method: 'DELETE' }),
    funnel: (days = 30, channel = 'site') => request('/storefront/funnel', { params: { days, channel } }),
    health: () => request('/storefront/health'),
  },

  blog: {
    posts: (params) => request('/blog/posts', { params }),
    post: (id) => request(`/blog/posts/${id}`),
    create: (data) => request('/blog/posts', { method: 'POST', body: data }),
    update: (id, data) => request(`/blog/posts/${id}`, { method: 'PUT', body: data }),
    remove: (id) => request(`/blog/posts/${id}`, { method: 'DELETE' }),
  },
  documents: {
    list: () => request('/documents'),
    save: (key, body) => request(`/documents/${key}`, { method: 'PUT', body: { body } }),
    preview: (key, body) => request(`/documents/${key}/preview`, { method: 'POST', body: { body } }),
  },
  landingPages: {
    list: () => request('/landing-pages'),
    get: (id) => request(`/landing-pages/${id}`),
    create: (data) => request('/landing-pages', { method: 'POST', body: data }),
    update: (id, data) => request(`/landing-pages/${id}`, { method: 'PUT', body: data }),
    publish: (id) => request(`/landing-pages/${id}/publish`, { method: 'POST' }),
    unpublish: (id) => request(`/landing-pages/${id}/unpublish`, { method: 'POST' }),
    remove: (id) => request(`/landing-pages/${id}`, { method: 'DELETE' }),
    stats: (id, days = 30) => request(`/landing-pages/${id}/stats`, { params: { days } }),
    domainStatus: (id, domain) => request(`/landing-pages/${id}/domain-status`, { params: { domain } }),
    domainConnect: (id) => request(`/landing-pages/${id}/domain-connect`, { method: 'POST' }),
    domainDisconnect: (id) => request(`/landing-pages/${id}/domain-disconnect`, { method: 'POST' }),
    generateSeo: (id, data) => request(`/landing-pages/${id}/seo-generate`, { method: 'POST', body: data }),
    cloudflareConfig: () => request('/landing-pages/cloudflare/config'),
    cloudflareSave: (apiToken, accountId = '') => request('/landing-pages/cloudflare/config', { method: 'PUT', body: { api_token: apiToken, account_id: accountId } }),
    cloudflareRemove: () => request('/landing-pages/cloudflare/config', { method: 'DELETE' }),
    cloudflareDomain: (domain) => request('/landing-pages/cloudflare/domain', { params: { domain } }),
    cloudflareSync: (domain) => request('/landing-pages/cloudflare/domain/sync', { method: 'POST', params: { domain } }),
    cloudflareStrict: (domain) => request('/landing-pages/cloudflare/domain/strict', { method: 'POST', params: { domain } }),
    preview: async (id) => {
      const response = await authorizedFetch(new URL(`${BASE}/landing-pages/${id}/preview`, window.location.origin))
      if (!response.ok) throw new ApiError(`Помилка ${response.status}`, response.status)
      return response.text()
    },
  },

  media: {
    list: (params = {}) => request('/media', { params }),
    // path — «products/photo.jpg» або старе «photo.jpg» з кореня.
    remove: (path) => request(`/media/${String(path).split('/').map(encodeURIComponent).join('/')}`, { method: 'DELETE' }),
    diagnostics: () => request('/media/diagnostics'),
    reorganize: (limit = 15) => request('/media/reorganize', { method: 'POST', params: { limit } }),
    upload: async (file, folder = 'other') => {
      // FormData, а не JSON: файл треба слати як є. Заголовок Content-Type
      // тут не ставимо навмисно — браузер додасть його разом із boundary,
      // без якого сервер не розбере тіло запиту.
      const body = new FormData()
      body.append('file', file)
      body.append('folder', folder)
      const response = await authorizedFetch(
        `${BASE}/media`, { method: 'POST', body }, 120000,
      )
      if (!response.ok) {
        let message = `Помилка ${response.status}`
        try {
          const data = await response.json()
          message = data.detail || message
        } catch {
          // Тіло не JSON — лишаємо код відповіді, він теж щось каже
        }
        throw new Error(message)
      }
      return response.json()
    },
  },

  // Додаткові Telegram-боти магазину (лише системний адміністратор).
  bots: {
    list: () => request('/bots'),
    add: (data) => request('/bots', { method: 'POST', body: data }),
    update: (id, data) => request(`/bots/${id}`, { method: 'PATCH', body: data }),
    check: (id) => request(`/bots/${id}/check`, { method: 'POST' }),
    remove: (id) => request(`/bots/${id}`, { method: 'DELETE' }),
  },

  logs: {
    services: () => request('/logs/services'),
    // Розділи журналу (сайт, панель, бот…) зі зведенням за добу.
    sections: (hours = 24) => request('/logs/sections', { params: { hours } }),
    events: ({ section, service } = {}) => request('/logs/events', {
      params: service ? { service } : { section: section || 'all' },
    }),

    // Через fetch із токеном: файл віддається лише системному
    // адміністраторові, а тег <a> заголовків не надсилає.
    //
    // Фільтри передаємо ті самі, що й на екран: файл має містити рівно
    // те, що людина бачить, і стільки записів, скільки вона вибрала.
    // full — увесь розділ (або файл сервісу) з усіма прокрученими копіями.
    download: async ({
      section, service, level, event, search, severity, limit, since, until,
      requestId, full,
    }) => {
      const params = logParams({
        level, event, search, severity, limit, since, until, requestId, full,
      })
      const path = service
        ? `/logs/${encodeURIComponent(service)}/download`
        : `/logs/sections/${encodeURIComponent(section || 'all')}/download`
      await saveFile(`${path}?${params}`,
        `elfar-${service || section || 'all'}${full ? '-full' : ''}.log`)
    },
    // Сирі файли (поточні й прокручені) одним архівом.
    archive: (scope = 'all') => saveFile(
      `/logs/archive?scope=${encodeURIComponent(scope)}`, `elfar-logs-${scope}.zip`),
    read: ({
      section, service, level, event, search, severity, limit, since, until, requestId,
    }) => {
      // URLSearchParams, а не склеювання рядків: у пошуку буває будь-що,
      // включно з пробілами та кирилицею.
      const params = logParams({
        level, event, search, severity, limit, since, until, requestId,
      })
      if (service) params.set('service', service)
      else params.set('section', section || 'all')
      return request(`/logs?${params.toString()}`)
    },
    alerts: () => request('/logs/alerts'),
    saveAlerts: (rules) => request('/logs/alerts', { method: 'PUT', body: { rules } }),
    testAlert: (section) => request('/logs/alerts/test', { method: 'POST', body: { section } }),
  },

  operators: {
    list: () => request('/operators'),
    create: (data) => request('/operators', { method: 'POST', body: data }),
    update: (id, data) => request(`/operators/${id}`, { method: 'PUT', body: data }),
    remove: (id) => request(`/operators/${id}`, { method: 'DELETE' }),
    purge: (id) => request(`/operators/${id}/purge`, { method: 'DELETE' }),
  },

  system: {
    modules: () => request('/system/modules'),
    readiness: () => request('/system/readiness'),
  },
  settings: {
    environment: () => request('/settings/environment'),
    env: {
      get: () => request('/settings/env'),
      update: (data) => request('/settings/env', { method: 'PUT', body: data }),
      rollback: (data) => request('/settings/env/rollback', { method: 'POST', body: data }),
      apply: (data) => request('/settings/env/apply', { method: 'POST', body: data }),
      checkBot: (token = '') => request('/settings/env/check-bot', { method: 'POST', body: { token } }),
    },
    salesdriveCheck: () => request('/integrations/salesdrive/check', { method: 'POST' }),
    salesdriveDictionaries: () => request('/integrations/salesdrive/dictionaries'),
    get: () => request('/settings'),
    update: (data) => request('/settings', { method: 'PUT', body: data }),
  },

  broadcasts: {
    list: () => request('/broadcasts'),
    get: (id) => request(`/broadcasts/${id}`),
    deliveries: (id, after = 0) => request(`/broadcasts/${id}/deliveries?after=${after}&limit=50`),
    segments: () => request('/broadcasts/segments'),
    // Стан планувальника для всіх ролей. Повний звіт модулів — лише адміністраторам.
    scheduler: () => request('/broadcasts/scheduler'),
    preview: (segment) => request('/broadcasts/preview', { method: 'POST', body: segment }),
    create: (data) => request('/broadcasts', { method: 'POST', body: data }),
    update: (id, data) => request(`/broadcasts/${id}`, { method: 'PUT', body: data }),
    send: (id) => request(`/broadcasts/${id}/send`, { method: 'POST' }),
    schedule: (id, scheduledAt) =>
      request(`/broadcasts/${id}/schedule`, {
        method: 'POST',
        body: { scheduled_at: scheduledAt },
      }),
    unschedule: (id) => request(`/broadcasts/${id}/unschedule`, { method: 'POST' }),
    remove: (id) => request(`/broadcasts/${id}`, { method: 'DELETE' }),
  },
}
