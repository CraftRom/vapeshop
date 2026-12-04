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

/** Заголовок і опис сторінки для вкладки браузера й попереднього перегляду. */
export function usePageMeta(title, description) {
  useEffect(() => {
    document.title = title ? `${title} — Vapora` : 'Vapora — каталог магазину'
    const meta = document.querySelector('meta[name="description"]')
    if (meta && description) meta.setAttribute('content', description.slice(0, 160))
  }, [title, description])
}
