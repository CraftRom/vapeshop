import { clearInitDataCache, getInitData } from './telegram'
import { clientLog } from './logger'
import { clearSupportRequests } from './supportRequests'
import { createGetCoordinator } from './requestCoordinator'

const BASE = '/api/shop'
const REQUEST_TIMEOUT_MS = 12000
const GET_RETRIES = 1
export const AUTH_FAILURE_EVENT = 'elfar:auth-failure'
let authFailure = ''
const getCoordinator = createGetCoordinator()

function isExpiredAuthMessage(message = '') {
  return String(message).toLowerCase().includes('сесію прострочено')
}

function authFailureError(message = authFailure || 'Сесію завершено') {
  const error = new Error(message)
  error.status = 401
  error.authFailure = true
  return error
}

function signalAuthFailure(message = 'Сесію завершено') {
  const normalized = String(message || 'Сесію завершено')
  if (authFailure) return
  authFailure = normalized
  getCoordinator.clear()
  clearInitDataCache()
  clearSupportRequests()
  clientLog('storefront.auth.invalidated', {
    level: isExpiredAuthMessage(normalized) ? 'info' : 'warning',
    message: normalized,
    once: 'auth-invalidated',
  })
  window.dispatchEvent(new CustomEvent(AUTH_FAILURE_EVENT, {
    detail: { message: normalized, expired: isExpiredAuthMessage(normalized) },
  }))
}


function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

function isTransientStatus(status) {
  return status === 408 || status === 425 || status === 429 || status >= 500
}

function retryAfterSeconds(res) {
  const raw = res.headers?.get?.('Retry-After')
  if (!raw) return 0
  const value = /^\d+(?:\.\d+)?$/.test(raw.trim()) ? Number(raw) : (Date.parse(raw) - Date.now()) / 1000
  return Number.isFinite(value) && value > 0 ? Math.ceil(value) : 0
}

function retryDelay(status, retryAfter, attempt, path) {
  if (!isTransientStatus(status) || retryAfter > 2) return null
  if (status === 502 && path.startsWith('/delivery/')) return null
  return Math.max(retryAfter * 1000, status === 429 ? 900 : 350 * attempt)
}

function canRetry() {
  return document.visibilityState !== 'hidden' && navigator.onLine !== false
}

async function fetchTimed(url, options, timeoutMs = REQUEST_TIMEOUT_MS) {
  const controller = new AbortController()
  const timeout = setTimeout(() => controller.abort(), timeoutMs)
  try {
    return await fetch(url, { ...options, signal: controller.signal })
  } finally {
    clearTimeout(timeout)
  }
}

async function responseDetail(res) {
  let detail = `Помилка ${res.status}`
  try {
    const data = await res.clone().json()
    if (typeof data?.detail === 'string') {
      detail = data.detail
    } else if (Array.isArray(data?.detail)) {
      detail = data.detail.map((i) => i.msg).filter(Boolean).join('; ') || detail
    }
  } catch {
    /* тіло не JSON — лишаємо код статусу */
  }
  return detail
}

function request(path, options = {}) {
  const { method = 'GET' } = options
  if (method !== 'GET' || authFailure) return performRequest(path, options)
  // The hash identifies an initData generation, without storing the raw
  // bearer payload as a map key. New account/signature gets a new gate.
  const signedHash = new URLSearchParams(getInitData()).get('hash') || ''
  return getCoordinator.run(path, signedHash, () => performRequest(path, options))
}

async function performRequest(path, { method = 'GET', body } = {}) {
  if (authFailure) throw authFailureError()
  const started = performance.now()
  const logPath = String(path).split('?')[0]
  const maxAttempts = method === 'GET' ? GET_RETRIES + 1 : 1

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    let res
    try {
      res = await fetchTimed(BASE + path, {
        method,
        // Дані вітрини персональні й змінюються у фоні (чат, профіль,
        // статуси, телефон). Telegram WebView не повинен віддавати старий
        // GET із власного HTTP cache.
        cache: 'no-store',
        headers: {
          ...(method !== 'GET' ? { 'Content-Type': 'application/json' } : {}),
          // Підписаний Telegram рядок — ним бекенд упізнає покупця.
          'X-Telegram-Init-Data': getInitData(),
        },
        body: body ? JSON.stringify(body) : undefined,
      })
    } catch (err) {
      const hidden = document.visibilityState === 'hidden'
      const retry = canRetry() && method === 'GET' && attempt < maxAttempts
      if (retry) {
        clientLog('storefront.api.retry', {
          level: 'warning',
          message: err?.name === 'AbortError' ? 'API timeout — повтор GET' : 'Мережева помилка — повтор GET',
          errorName: err?.name || '', method, endpoint: logPath, attempt,
          durationMs: Math.round(performance.now() - started),
        })
        await wait(350 * attempt)
        continue
      }

      // При закритті/згортанні Telegram WebView браузер обриває всі fetch.
      // Це не серверна аварія, тому не засмічуємо журнал шістьма однаковими
      // error-подіями від паралельного refresh().
      if (!hidden) {
        clientLog('storefront.api.network_error', {
          level: 'error',
          message: err?.name === 'AbortError' ? 'API timeout' : (err?.message || 'network error'),
          errorName: err?.name || '', method, endpoint: logPath,
          durationMs: Math.round(performance.now() - started),
        })
      }
      if (err?.name === 'AbortError') {
        const timeoutError = new Error('Сервер не відповідає. Спробуйте ще раз.')
        timeoutError.name = 'TimeoutError'
        throw timeoutError
      }
      throw err
    }

    if (!res.ok) {
      const detail = await responseDetail(res)
      if (res.status === 401) {
        signalAuthFailure(detail)
        throw authFailureError(detail)
      }
      // Сервер прямо каже, що сервіс на паузі (Retry-After на 503, як у
      // довідника Нової пошти). Повтор через 350 мс гарантовано впаде й лише
      // затримає покупця — краще одразу показати запасний шлях.
      const retryAfter = retryAfterSeconds(res)
      const delay = retryDelay(res.status, retryAfter, attempt, logPath)
      if (method === 'GET' && attempt < maxAttempts && canRetry() && delay !== null) {
        clientLog('storefront.api.retry', {
          level: 'warning', message: `${detail} — повтор GET`, status: res.status,
          method, endpoint: logPath, attempt,
          durationMs: Math.round(performance.now() - started),
        })
        await wait(delay)
        continue
      }

      clientLog('storefront.api.http_error', {
        level: res.status >= 500 ? 'error' : 'warning',
        message: detail,
        status: res.status,
        method, endpoint: logPath,
        durationMs: Math.round(performance.now() - started),
      })
      const error = new Error(detail)
      error.status = res.status
      if (retryAfter) error.retryAfter = retryAfter
      throw error
    }

    return res.status === 204 ? null : res.json()
  }

  throw new Error('Не вдалося виконати запит')
}

function parseEventBlock(block) {
  let event = 'message'
  const data = []
  for (const line of block.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    if (line.startsWith('data:')) data.push(line.slice(5).trimStart())
  }
  if (!data.length) return null
  try { return { event, payload: JSON.parse(data.join('\n')) } } catch { return null }
}

export async function consumeOrderEvents(onOrder, signal) {
  if (authFailure) throw authFailureError()
  const initData = getInitData()
  if (!initData) throw new Error('Telegram initData відсутній')
  const res = await fetch(`${BASE}/orders/stream`, {
    headers: {
      Accept: 'text/event-stream',
      'X-Telegram-Init-Data': initData,
    },
    cache: 'no-store',
    signal,
  })
  if (!res.ok || !res.body) {
    const detail = await responseDetail(res)
    if (signal?.aborted) return
    if (res.status === 401) {
      signalAuthFailure(detail)
      throw authFailureError(detail)
    }
    const error = new Error(detail)
    error.status = res.status
    error.retryAfter = retryAfterSeconds(res)
    throw error
  }
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  while (!signal?.aborted) {
    const { value, done } = await reader.read()
    if (done) return
    buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n')
    let boundary = buffer.indexOf('\n\n')
    while (boundary >= 0) {
      const block = buffer.slice(0, boundary)
      buffer = buffer.slice(boundary + 2)
      boundary = buffer.indexOf('\n\n')
      const parsed = parseEventBlock(block)
      if (parsed?.event === 'order') onOrder(parsed.payload)
    }
  }
}

export const api = {
  config: () => request('/config'),
  // Стартові дані одним запитом — замість шести окремих
  bootstrap: () => request('/bootstrap'),
  confirmAge: () => request('/age-confirm', { method: 'POST' }),

  categories: () => request('/categories'),
  subcategories: () => request('/subcategories'),
  product: (id) => request(`/products/${id}`),
  productPhoto: async (productId) => {
    if (authFailure) throw authFailureError()
    const endpoint = `/products/${productId}/photo`
    for (let attempt = 1; attempt <= GET_RETRIES + 1; attempt += 1) {
      let res
      try {
        res = await fetchTimed(`${BASE}${endpoint}`, {
          headers: { 'X-Telegram-Init-Data': getInitData() },
          cache: 'no-store',
        }, 60000)
      } catch (err) {
        if (canRetry() && attempt <= GET_RETRIES) {
          await wait(350 * attempt)
          continue
        }
        throw err
      }
      if (res.status === 401) {
        const detail = await responseDetail(res)
        signalAuthFailure(detail)
        throw authFailureError(detail)
      }
      const delay = retryDelay(res.status, retryAfterSeconds(res), attempt, endpoint)
      if (!res.ok && attempt <= GET_RETRIES && canRetry() && delay !== null) {
        await wait(delay)
        continue
      }
      if (!res.ok) {
        const error = new Error(`Не вдалося завантажити фото (${res.status})`)
        error.status = res.status
        throw error
      }
      return URL.createObjectURL(await res.blob())
    }
    throw new Error('Не вдалося завантажити фото')
  },
  products: ({ categoryId, subcategoryId, uncategorized, search, limit, offset } = {}) => {
    const q = new URLSearchParams()
    if (categoryId) q.set('category_id', categoryId)
    if (subcategoryId) q.set('subcategory_id', subcategoryId)
    if (uncategorized) q.set('uncategorized', 'true')
    if (search) q.set('search', search)
    if (limit !== undefined) q.set('limit', limit)
    if (offset !== undefined) q.set('offset', offset)
    const qs = q.toString()
    return request(`/products${qs ? `?${qs}` : ''}`)
  },

  cart: () => request('/cart'),
  changeCart: (productId, delta) =>
    request('/cart', { method: 'POST', body: { product_id: productId, delta } }),
  clearCart: () => request('/cart', { method: 'DELETE' }),
  removeCartLine: productId => request(`/cart/${productId}`, {method:'DELETE'}),

  checkPromo: (code) => request('/promo/check', { method: 'POST', body: { code } }),
  profile: () => request('/profile'),
  siteLinkCode: () => request('/account/link/request', { method: 'POST' }),
  contactPhone: () => request(`/contact-phone?_=${Date.now()}`),
  orders: (params) => request('/orders' + (params ? '?' + new URLSearchParams(params) : '')),
  activeOrders: () => request('/orders/active'),
  chattableOrders: () => request('/orders/chattable'),
  visit: (data) => request('/analytics/visit', { method: 'POST', body: data }),
  checkoutQuote: (data) => request('/checkout/quote', { method: 'POST', body: data }),
  checkout: (data) => request('/checkout', { method: 'POST', body: data }),

  // Довідник Нової пошти. Ходимо через свій бекенд, а не напряму до
  // перевізника: ключ приватний, а політика безпеки вітрини й так
  // дозволяє запити лише на власний домен.
  // Вкладення йде окремим шляхом: multipart, а не JSON, тож спільний
  // request() з його заголовками тут не підходить.
  // Вкладення тягнемо як двійкові дані, а не посилання в src: до запиту
  // треба додати підпис Telegram, а тег <img> заголовків не надсилає.
  chatFile: async (orderId, messageId, support = false) => {
    if (authFailure) throw authFailureError()
    const started = performance.now()
    const endpoint = support ? `/support/threads/${orderId}/files/${messageId}` : `/orders/${orderId}/chat/${messageId}/file`

    for (let attempt = 1; attempt <= GET_RETRIES + 1; attempt += 1) {
      let res
      try {
        res = await fetchTimed(`${BASE}${endpoint}`, {
          headers: { 'X-Telegram-Init-Data': getInitData() },
          cache: 'no-store',
        }, 60000)
      } catch (err) {
        const hidden = document.visibilityState === 'hidden'
        if (canRetry() && attempt <= GET_RETRIES) {
          clientLog('storefront.api.retry', {
            level: 'warning', message: 'Вкладення чату: повтор GET',
            errorName: err?.name || '', method: 'GET', endpoint, attempt,
            durationMs: Math.round(performance.now() - started),
          })
          await wait(350 * attempt)
          continue
        }
        if (!hidden) {
          clientLog('storefront.api.network_error', {
            level: 'error', message: err?.name === 'AbortError' ? 'API timeout' : (err?.message || 'network error'),
            errorName: err?.name || '', method: 'GET', endpoint,
            durationMs: Math.round(performance.now() - started),
          })
        }
        if (err?.name === 'AbortError') {
          const timeoutError = new Error('Сервер не відповідає. Спробуйте ще раз.')
          timeoutError.name = 'TimeoutError'
          throw timeoutError
        }
        throw err
      }

      if (res.status === 401) {
        const detail = await responseDetail(res)
        signalAuthFailure(detail)
        throw authFailureError(detail)
      }
      const delay = retryDelay(res.status, retryAfterSeconds(res), attempt, endpoint)
      if (!res.ok && attempt <= GET_RETRIES && canRetry() && delay !== null) {
        clientLog('storefront.api.retry', {
          level: 'warning', message: `Вкладення чату: HTTP ${res.status} — повтор GET`,
          status: res.status, method: 'GET', endpoint, attempt,
          durationMs: Math.round(performance.now() - started),
        })
        await wait(delay)
        continue
      }
      if (!res.ok) {
        clientLog('storefront.api.http_error', {
          level: res.status >= 500 ? 'error' : 'warning',
          message: `Вкладення чату: HTTP ${res.status}`,
          status: res.status, method: 'GET', endpoint,
          durationMs: Math.round(performance.now() - started),
        })
        const error = new Error(
          res.status === 410
            ? 'Вкладення видалене за строком зберігання'
            : res.status === 413 ? 'Файл завеликий для перегляду через Telegram'
            : res.status === 403 ? 'Немає доступу до вкладення'
            : 'Не вдалося завантажити вкладення',
        )
        error.status = res.status
        throw error
      }
      return URL.createObjectURL(await res.blob())
    }

    throw new Error('Не вдалося завантажити вкладення')
  },

  chatMedia: async (orderId, file, support = false) => {
    if (authFailure) throw authFailureError()
    const body = new FormData()
    body.append('file', file)
    const started = performance.now()
    const endpoint = support ? `/support/threads/${orderId}/media` : `/orders/${orderId}/chat/media`
    let res
    try {
      res = await fetchTimed(`${BASE}${endpoint}`, {
        method: 'POST',
        headers: { 'X-Telegram-Init-Data': getInitData() },
        body,
      }, 60000)
    } catch (err) {
      clientLog('storefront.api.network_error', {
        level: 'error', message: err?.name === 'AbortError' ? 'API timeout' : (err?.message || 'network error'),
        errorName: err?.name || '', method: 'POST', endpoint,
        durationMs: Math.round(performance.now() - started),
      })
      if (err?.name === 'AbortError') {
        const timeoutError = new Error('Вкладення не завантажилось вчасно. Спробуйте ще раз.')
        timeoutError.name = 'TimeoutError'
        throw timeoutError
      }
      throw err
    }
    if (!res.ok) {
      let detail = `Помилка ${res.status}`
      try {
        detail = (await res.json()).detail || detail
      } catch {
        /* тіло не JSON — лишаємо код статусу */
      }
      if (res.status === 401) {
        signalAuthFailure(detail)
        throw authFailureError(detail)
      }
      clientLog('storefront.api.http_error', {
        level: res.status >= 500 ? 'error' : 'warning',
        message: detail, status: res.status, method: 'POST', endpoint,
        durationMs: Math.round(performance.now() - started),
      })
      const error = new Error(detail)
      error.status = res.status
      throw error
    }
    return res.json()
  },

  cancelOrder: (id) => request(`/orders/${id}/cancel`, { method: 'POST' }),

  delivery: {
    cities: (q, page = 1) => request(`/delivery/cities?q=${encodeURIComponent(q)}&page=${page}`),
    price: (cityRef, settlementRef, method, paymentMethod) =>
      request(
        `/delivery/price?city_ref=${encodeURIComponent(cityRef || '')}` +
        `&settlement_ref=${encodeURIComponent(settlementRef || '')}` +
        `&method=${encodeURIComponent(method)}` +
        `&payment_method=${encodeURIComponent(paymentMethod)}`,
      ),
    warehouses: (cityRef, settlementRef, q = '', page = 1) =>
      request(
        `/delivery/warehouses?city_ref=${encodeURIComponent(cityRef || '')}` +
        `&settlement_ref=${encodeURIComponent(settlementRef || '')}` +
        `&q=${encodeURIComponent(q)}&page=${page}`,
      ),
    streets: (settlementRef, q, page = 1) =>
      request(`/delivery/streets?settlement_ref=${encodeURIComponent(settlementRef || '')}` +
        `&q=${encodeURIComponent(q)}&page=${page}`),
  },

  wishlists: {
    list: () => request('/wishlists'),
    create: (name) => request('/wishlists', { method: 'POST', body: { name } }),
    rename: (id, name) => request(`/wishlists/${id}`, { method: 'PUT', body: { name } }),
    remove: (id) => request(`/wishlists/${id}`, { method: 'DELETE' }),
    // Один ендпоінт і додає, і прибирає — стан кнопки завжди відповідає серверу
    toggle: (id, productId) =>
      request(`/wishlists/${id}/items`, { method: 'POST', body: { product_id: productId } }),
  },

  support: {
    list: before => request('/support/threads' + (before ? `?before_id=${before}` : '')),
    start: () => request('/support/threads', {method:'POST'}),
    get: id => request(`/support/threads/${id}`),
    messages: (id, params={}) => request(`/support/threads/${id}/messages?${new URLSearchParams(params)}`),
    send: (id, text, request_id) => request(`/support/threads/${id}/messages`, {method:'POST',body:{text,request_id}}),
    close: id => request(`/support/threads/${id}/close`, {method:'POST'}),
  },

  chat: {
    access: (orderId) => request(`/orders/${orderId}/chat/access`),
    read: (orderId, messageIds) => request(`/orders/${orderId}/chat/read`, { method: 'POST', body: { message_ids: messageIds } }),
    list: (orderId, afterId = null) => request(`/orders/${orderId}/chat${afterId != null ? `?after_id=${encodeURIComponent(afterId)}` : ''}`),
    older: (orderId, beforeId, limit = 100) => request(
      `/orders/${orderId}/chat?before_id=${encodeURIComponent(beforeId)}&limit=${encodeURIComponent(limit)}`
    ),
    send: (orderId, text) =>
      request(`/orders/${orderId}/chat`, { method: 'POST', body: { text } }),
  },
}
