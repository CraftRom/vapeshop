import { useEffect } from 'react'
import { RouterProvider, useHeadSync, useRoute } from './router.jsx'
import { idFrom, session, useConfig } from './core.js'
import { AgeGate, BottomNav, Footer, Header, MiniCart } from './ui.jsx'
import { Snow } from './Snow.jsx'
import { Catalog, Category, Favorites, Home, Product, Search } from './pages/shop.jsx'
import { Cart, Checkout, OrderStatus } from './pages/cart.jsx'
import { Login, Profile } from './pages/account.jsx'
import { Article, Blog, Contacts, DocPage, Maintenance, NotFound } from './pages/content.jsx'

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
  return (
    <>
      <Header />
      {/* key: нова сторінка — новий <main>, і з ним анімація появи (styles.css: .page-in). */}
      <main key={path} id="main" className="wrap page-in" tabIndex={-1}>{page(path)}</main>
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
