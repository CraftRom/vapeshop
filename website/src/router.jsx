import { createContext, useContext, useEffect, useState } from 'react'

// Маршрутизація без бібліотеки (як у ACCORD): History API, справжні
// посилання <a href> — Ctrl/Cmd-клік, середня кнопка й копіювання адреси
// працюють як у звичайному сайті.
const read = () => location.pathname + location.search
const RouteContext = createContext({ path: '/', search: '', go: () => {} })

export function RouterProvider({ children }) {
  const [route, setRoute] = useState(read)
  useEffect(() => {
    const pop = () => setRoute(read())
    window.addEventListener('popstate', pop)
    return () => window.removeEventListener('popstate', pop)
  }, [])
  function go(to, { replace = false, scroll = true } = {}) {
    if (read() !== to) history[replace ? 'replaceState' : 'pushState'](null, '', to)
    setRoute(to)
    if (scroll) window.scrollTo({ top: 0, behavior: 'instant' })
  }
  const [path, query = ''] = route.split('?')
  return <RouteContext.Provider value={{ path, search: query, params: new URLSearchParams(query), go }}>{children}</RouteContext.Provider>
}

export const useRoute = () => useContext(RouteContext)

export function Link({ to, children, onClick, ...rest }) {
  const { go, path } = useRoute()
  const follow = (event) => {
    onClick?.(event)
    if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return
    event.preventDefault()
    go(to)
  }
  const current = to === path || (to !== '/' && path.startsWith(to + '/'))
  return <a href={to} onClick={follow} aria-current={rest['aria-current'] ?? (to === path ? 'page' : undefined)} data-active={current || undefined} {...rest}>{children}</a>
}

// ---------------------------------------------------------------- теги <head>
//
// Title, description, canonical, Open Graph і JSON-LD для кожної адреси
// складає сервер (shop/services/seo.py) і nginx вставляє їх у index.html.
// Google індексує сторінку ПІСЛЯ виконання JavaScript, тож клієнт не має
// їх перезаписувати власною версією: раніше тут ставився «Назва — Vapora»
// і сирий опис, і Google бачив не SEO-заголовок з панелі, а цей.
//
// Тому: на першому завантаженні теги сервера лишаються як є. Після переходу
// всередині сайту клієнт бере той самий фрагмент з /api/public/seo/head —
// і вкладка, і посилання «поділитися», і canonical збігаються з сервером.
// usePageMeta лишається запасним варіантом, коли сервер недоступний
// (vite dev, збій API): тоді діє заголовок, який дала сторінка.

const MANAGED = ['title', 'meta[name="description"]', 'meta[name="robots"]', 'link[rel="canonical"]', 'link[rel="alternate"][hreflang]',
  'meta[property^="og:"]', 'meta[property^="product:"]', 'meta[property^="article:"]', 'meta[name^="twitter:"]', 'script[type="application/ld+json"]'].join(',')
const fallback = { title: '', description: '' }
let synced = typeof document !== 'undefined' ? read() : ''
let serverHead = typeof document !== 'undefined' && Boolean(document.querySelector('meta[name="robots"]'))
let ticket = 0

/** Завершені речення опису, що вміщаються в сніпет: не обриваємо думку на півслові. */
export function wholeSentences(text, limit = 160) {
  const plain = String(text || '').replace(/^\s*#{1,6}.*$/gm, ' ')
    .replace(/\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/[*_`>]/g, '').replace(/\s+/g, ' ').trim()
  let out = ''
  for (const part of plain.match(/[^.!?]+[.!?]+(?=\s|$)|.+$/g) || []) {
    const next = (out + ' ' + part.trim()).trim()
    if (next.length > limit) break
    out = next
  }
  return out
}

function applyFallback() {
  document.title = fallback.title ? `${fallback.title} — Vapora` : 'Vapora — каталог магазину'
  const meta = document.querySelector('meta[name="description"]')
  const description = wholeSentences(fallback.description)
  if (meta && description) meta.setAttribute('content', description)
}

/** Підставляє в <head> фрагмент сервера: старі керовані теги геть, нові — замість них. */
export function applyHead(html) {
  const parsed = new DOMParser().parseFromString(`<!doctype html><html><head>${html}</head><body></body></html>`, 'text/html')
  const fresh = [...parsed.head.children].filter((node) => node.matches(MANAGED))
  if (!fresh.some((node) => node.tagName === 'TITLE')) return false
  document.head.querySelectorAll(MANAGED).forEach((node) => node.remove())
  fresh.forEach((node) => document.head.appendChild(document.importNode(node, true)))
  return true
}

/** Після переходу всередині сайту: теги нової адреси з сервера. */
export function useHeadSync() {
  const { path, search } = useRoute()
  useEffect(() => {
    const target = path + (search ? '?' + search : '')
    if (target === synced) { if (!serverHead) applyFallback(); return }
    synced = target
    const mine = ++ticket
    let done = false
    // Поки фрагмент їде — хоча б заголовок вкладки нової сторінки.
    const early = setTimeout(() => mine === ticket && !done && applyFallback(), 0)
    fetch('/api/public/seo/head?path=' + encodeURIComponent(target), { credentials: 'same-origin' })
      .then((res) => (res.ok ? res.text() : Promise.reject(new Error(String(res.status)))))
      .then((html) => { done = true; if (mine === ticket && applyHead(html)) serverHead = true; else if (mine === ticket) applyFallback() })
      .catch(() => { if (mine === ticket) { serverHead = false; applyFallback() } })
    return () => clearTimeout(early)
  }, [path, search])
}

/** Запасний заголовок і опис сторінки — коли теги сервера недоступні. */
export function usePageMeta(title, description) {
  useEffect(() => {
    fallback.title = title || ''
    fallback.description = description || ''
    if (!serverHead) applyFallback()
  }, [title, description])
}
