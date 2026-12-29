import { Component, Suspense, lazy, useEffect } from 'react'
import { RouterProvider, useHeadSync, useRoute } from './router.jsx'
import { idFrom, session, tabStorage, useConfig } from './core.js'
import { AgeGate, BottomNav, ErrorState, Footer, Header, MiniCart, Maintenance, NotFound, loadMarkdown } from './ui.jsx'
import { Snow } from './Snow.jsx'
import { Catalog, Category, Favorites, Home, Product, Search } from './pages/shop.jsx'

// Каталог і товар — у стартовому шматку (з них заходять із пошуку); кошик з оформленням,
// кабінет і блог/довідка — окремими шматками, які вантажаться при першому переході.
const loadCart = () => import('./pages/cart.jsx')
const loadAccount = () => import('./pages/account.jsx')
const loadGrowth = () => import('./growth.jsx')
const loadContent = () => import('./pages/content.jsx')
// Після деплою старі шматки зникають: вкладка, відкрита до нього, отримає 404 на import().
// Тоді один раз перезавантажуємо сторінку (нова index.html знає нові імена); вдруге — показуємо помилку.
const RELOADED = 'vapora.chunk-reload'
function fresh(load) {
  return () => load().then((module) => { tabStorage.remove(RELOADED); return module }, (error) => {
    if (tabStorage.get(RELOADED) || !tabStorage.set(RELOADED, '1')) throw error
    location.reload()
    return new Promise(() => {})
  })
}
const part = (load, name) => lazy(() => fresh(load)().then((module) => ({ default: module[name] })))
const Cart = part(loadCart, 'Cart'), Checkout = part(loadCart, 'Checkout'), OrderStatus = part(loadCart, 'OrderStatus')
const Login = part(loadAccount, 'Login'), Profile = part(loadAccount, 'Profile')
const ReviewInvite = part(loadGrowth, 'ReviewInvite')
const Article = part(loadContent, 'Article'), Blog = part(loadContent, 'Blog')
const Contacts = part(loadContent, 'Contacts'), DocPage = part(loadContent, 'DocPage')

/** Сторінка-шматок так і не завантажилась: повідомлення з повтором замість порожнього екрана. */
class ChunkError extends Component {
  state = { error: null }
  static getDerivedStateFromError(error) { return { error } }
  render() {
    if (!this.state.error) return this.props.children
    return <ErrorState error={{ message: 'Перевірте зʼєднання й повторіть спробу.' }} onRetry={() => location.reload()} />
  }
}

/** Після завантаження сторінки і паузи, коли браузер вільний, підтягуємо шматки наперед:
    перехід у кошик чи довідку — без очікування, а перший екран не ділить з ними мережу й процесор. */
function usePrefetch() {
  useEffect(() => {
    const idle = window.requestIdleCallback || ((fn) => setTimeout(fn, 1))
    let timer = 0
    const start = () => { timer = setTimeout(() => idle(() => { for (const load of [loadCart, loadMarkdown, loadContent, loadAccount]) load().catch(() => {}) }, { timeout: 5000 }), 3000) }
    if (document.readyState === 'complete') start()
    else window.addEventListener('load', start, { once: true })
    return () => { clearTimeout(timer); window.removeEventListener('load', start) }
  }, [])
}

const DOCS = ['about', 'delivery', 'payment', 'returns', 'privacy', 'terms', 'offer']

/** Таблиця маршрутів сайту. Повертає сторінку для поточного шляху. */
export function page(path) {
  const parts = path.replace(/\/+$/, '').split('/').filter(Boolean)
  const [head, second, third] = parts
  if (!head) return <Home />
  if (parts.length > 3) return <NotFound />
  switch (head) {
    case 'catalog': return second ? <Category key={second + '/' + (third || '')} part={second} subPart={third} /> : <Catalog />
    case 'product': return second && idFrom(second) && !third ? <Product key={second} part={second} /> : <NotFound />
    case 'search': return <Search />
    case 'favorites': return <Favorites />
    case 'cart': return <Cart />
    case 'checkout': return <Checkout />
    case 'order': return second && /^\d+$/.test(second) ? <OrderStatus key={second} id={Number(second)} /> : <NotFound />
    case 'login': return <Login />
    case 'profile': return !second ? <Profile /> : ['orders', 'settings'].includes(second) && !third ? <Profile tab={second} /> : <NotFound />
    case 'review': return second ? <NotFound /> : <ReviewInvite />
    case 'blog': return <BlogRoute second={second} third={third} />
    case 'contacts': return <Contacts />
    case 'maintenance': return <Maintenance />
    default: return DOCS.includes(head) && !second ? <DocPage key={head} docKey={head} /> : <NotFound />
  }
}

/** Блог можна вимкнути в панелі: тоді /blog — звичайна сторінка «не знайдено». */
function BlogRoute({ second, third }) {
  const config = useConfig()
  if (config.data?.blog_enabled === false) return <NotFound />
  if (!config.data && !config.error) return null  // не запитуємо статті, доки не відомо, чи блог увімкнено
  return second ? (third ? <NotFound /> : <Article key={second} slug={second} />) : <Blog />
}

function Layout() {
  const { path } = useRoute()
  useHeadSync()
  useEffect(() => { session().catch(() => {}) }, [])
  usePrefetch()
  return (
    <>
      <Header />
      {/* key: нова сторінка — новий <main>, і з ним анімація появи (styles.css: .page-in). */}
      <main key={path} id="main" className="wrap page-in" tabIndex={-1}>
        <ChunkError><Suspense fallback={<div className="page-loading" aria-busy="true" />}>{page(path)}</Suspense></ChunkError>
      </main>
      <Footer />
      <BottomNav />
      <MiniCart />
      <AgeGate />
      <Snow />
    </>
  )
}

export default function App() {
  return <RouterProvider><Layout /></RouterProvider>
}
