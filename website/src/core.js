// Ядро сайту: запити до API, кошик, обране, історія пошуку, форматування.
// Кошик і обране живуть у localStorage: сайт працює без входу, а ціни й
// наявність щоразу перевіряє сервер (/api/web/cart/check, /checkout/quote).
import { useEffect, useState, useSyncExternalStore } from 'react'
import { track } from './funnel.js'

// ------------------------------------------------------------------ API

let csrf = ''
let sessionPromise = null

export class ApiError extends Error {
  constructor(message, status, data) { super(message); this.status = status; this.data = data }
}

async function parse(response) {
  const text = await response.text()
  let data = null
  try { data = text ? JSON.parse(text) : null } catch { data = null }
  if (!response.ok) {
    const detail = data && data.detail
    const message = typeof detail === 'string' ? detail
      : Array.isArray(detail) ? detail.map((d) => d.msg).filter(Boolean).join('; ')
      : response.status >= 500 ? 'Сервер тимчасово недоступний. Повторіть спробу.' : 'Не вдалося виконати запит'
    throw new ApiError(message, response.status, data)
  }
  return data
}

export async function api(path, { method = 'GET', body, signal } = {}) {
  const headers = { Accept: 'application/json' }
  if (method !== 'GET') {
    if (!csrf) await session()
    headers['Content-Type'] = 'application/json'
    headers['X-CSRF-Token'] = csrf
  }
  let response
  try {
    response = await fetch(path, { method, headers, body: body === undefined ? undefined : JSON.stringify(body), credentials: 'same-origin', signal })
  } catch (error) {
    if (error.name === 'AbortError') throw error
    throw new ApiError('Немає звʼязку з сервером. Перевірте інтернет і повторіть.', 0, null)
  }
  return parse(response)
}

/** Сесія сайту: CSRF-токен і стан входу. Один запит на завантаження сторінки. */
export function session(force = false) {
  if (!sessionPromise || force) {
    sessionPromise = api('/api/web/session').then((data) => { csrf = data.csrf || ''; accountStore.set(data.account || { signed_in: false }); return data })
      .catch((error) => { sessionPromise = null; throw error })
  }
  return sessionPromise
}

// ------------------------------------------------------------------ сховища

// Доступ до сховища вкладки може бути заборонений або вичерпано квоту.
// Запис повертає ознаку успіху, щоб не зациклити перезавантаження сторінки.
export const tabStorage = {
  get(key) {
    try { return sessionStorage.getItem(key) } catch { return null }
  },
  set(key, value) {
    try { sessionStorage.setItem(key, value); return true } catch { return false }
  },
  remove(key) {
    try { sessionStorage.removeItem(key) } catch { /* сховище недоступне */ }
  },
}

function store(key, initial) {
  let value = initial
  try { const raw = localStorage.getItem(key); if (raw) value = JSON.parse(raw) } catch { value = initial }
  const listeners = new Set()
  const api = {
    get: () => value,
    set(next) {
      value = typeof next === 'function' ? next(value) : next
      try { localStorage.setItem(key, JSON.stringify(value)) } catch { /* приватний режим */ }
      listeners.forEach((fn) => fn())
    },
    subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn) },
  }
  // Інша вкладка змінила кошик — оновлюємо й цю.
  if (typeof window !== 'undefined') window.addEventListener('storage', (event) => {
    if (event.key !== key) return
    try { value = event.newValue ? JSON.parse(event.newValue) : initial } catch { value = initial }
    listeners.forEach((fn) => fn())
  })
  return api
}

function memory(initial) {
  let value = initial
  const listeners = new Set()
  return { get: () => value, set(next) { value = next; listeners.forEach((fn) => fn()) }, subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn) } }
}

export const cartStore = store('vapora.cart', [])
export const favoritesStore = store('vapora.favorites', [])
export const historyStore = store('vapora.search-history', [])
export const ageStore = store('vapora.age-confirmed', false)
// Товари, про надходження яких покупець попросив повідомити (сервер — джерело правди).
export const alertsStore = store('vapora.stock-alerts', [])
export const alertPhoneStore = store('vapora.alert-phone', '')
export const accountStore = memory({ signed_in: false })
export const drawerStore = memory(false)

export const useStore = (s) => useSyncExternalStore(s.subscribe, s.get, s.get)

export const MAX_QTY = 99

export function addToCart(product, qty = 1) {
  track('add_to_cart')
  cartStore.set((lines) => {
    const found = lines.find((l) => l.product_id === product.id)
    const limit = Math.min(MAX_QTY, product.stock || MAX_QTY)
    if (found) return lines.map((l) => l.product_id === product.id ? { ...l, qty: Math.min(limit, l.qty + qty), price: product.price } : l)
    if (lines.length >= 30) return lines
    return [...lines, { product_id: product.id, qty: Math.min(limit, qty), price: product.price, name: product.name }]
  })
}
export const setQty = (id, qty) => cartStore.set((lines) => lines.map((l) => l.product_id === id ? { ...l, qty: Math.max(1, Math.min(MAX_QTY, qty)) } : l))
export const removeLine = (id) => cartStore.set((lines) => lines.filter((l) => l.product_id !== id))
export const clearCart = () => cartStore.set([])
export const toggleFavorite = (id) => favoritesStore.set((ids) => ids.includes(id) ? ids.filter((x) => x !== id) : [id, ...ids].slice(0, 200))

export function rememberSearch(q) {
  const term = q.trim()
  if (term.length < 2) return
  historyStore.set((items) => [term, ...items.filter((x) => x.toLowerCase() !== term.toLowerCase())].slice(0, 8))
}

// ------------------------------------------------------------------ дані

let catalogPromise = null
let configPromise = null

export function loadCatalog(force = false) {
  if (!catalogPromise || force) catalogPromise = api('/api/public/catalog').catch((e) => { catalogPromise = null; throw e })
  return catalogPromise
}
export function loadConfig() {
  if (!configPromise) configPromise = api('/api/public/site-config').catch((e) => { configPromise = null; throw e })
  return configPromise
}

/** Стан асинхронного завантаження: {data, error, loading, reload}. */
export function useLoad(loader, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const [tick, setTick] = useState(0)
  useEffect(() => {
    let live = true
    setState((s) => ({ ...s, loading: true, error: null }))
    Promise.resolve().then(loader).then((data) => live && setState({ data, error: null, loading: false }))
      .catch((error) => live && setState({ data: null, error, loading: false }))
    return () => { live = false }
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, tick])
  return { ...state, reload: () => setTick((t) => t + 1) }
}

export const useCatalog = () => useLoad(() => loadCatalog())
export const useConfig = () => useLoad(() => loadConfig())

// ------------------------------------------------------------------ формат

const money = new Intl.NumberFormat('uk-UA', { minimumFractionDigits: 0, maximumFractionDigits: 2 })
export const uah = (value) => `${money.format(Number(value || 0))} грн`

/** Обкладинка кожної категорії: перший товар із фото (спершу ті, що в наявності), у порядку каталогу.
 *  Товар без категорії, але із субкатегорією, належить її категорії. */
export function categoryCovers(data) {
  const covers = new Map()
  if (!data) return covers
  const parent = new Map((data.subcategories || []).map((s) => [s.id, s.category_id]))
  for (const inStockOnly of [true, false]) {
    for (const p of data.products || []) {
      if (!p.photo || (inStockOnly && !(p.stock > 0))) continue
      const id = p.category_id || parent.get(p.subcategory_id)
      if (id && !covers.has(id)) covers.set(id, p)
    }
  }
  return covers
}

export function plural(n, one, few, many) {
  const a = Math.abs(n) % 100, b = a % 10
  if (a > 10 && a < 20) return many
  if (b > 1 && b < 5) return few
  if (b === 1) return one
  return many
}

export const date = (value) => value ? new Date(value).toLocaleDateString('uk-UA', { day: 'numeric', month: 'long', year: 'numeric' }) : ''

const TRANSLIT = { а: 'a', б: 'b', в: 'v', г: 'h', ґ: 'g', д: 'd', е: 'e', є: 'ie', ж: 'zh', з: 'z', и: 'y', і: 'i', ї: 'i', й: 'i', к: 'k', л: 'l', м: 'm', н: 'n', о: 'o', п: 'p', р: 'r', с: 's', т: 't', у: 'u', ф: 'f', х: 'kh', ц: 'ts', ч: 'ch', ш: 'sh', щ: 'shch', ь: '', ю: 'iu', я: 'ia', 'ʼ': '', "'": '' }
export function slug(text) {
  return String(text || '').toLowerCase().split('').map((c) => TRANSLIT[c] ?? c).join('')
    .replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 60)
}
export const productPath = (p) => `/product/${p.id}-${slug(p.name)}`
export const categoryPath = (c) => `/catalog/${c.id}-${slug(c.name)}`
/** Субкатегорія — власна сторінка в категорії (бренд, лінійка): /catalog/1-odnorazky/11-elf-bar. */
export const subcategoryPath = (c, s) => `${categoryPath(c)}/${s.id}-${slug(s.name)}`
export const idFrom = (part) => Number(String(part || '').split('-')[0]) || 0

export function availability(p) {
  if (!p || p.stock <= 0) return { label: 'Немає в наявності', tone: 'out' }
  if (p.stock <= 3) return { label: `Закінчується · ${p.stock} шт.`, tone: 'low' }
  return { label: 'В наявності', tone: 'in' }
}

export function searchProducts(products, q) {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean)
  if (!words.length) return []
  return products.filter((p) => {
    const hay = `${p.name} ${p.sku} ${p.category_name || ''} ${p.subcategory_name || ''}`.toLowerCase()
    return words.every((w) => hay.includes(w))
  })
}
