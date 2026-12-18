// Анімації сайту: переходи між сторінками, міні-кошик, «політ» товару в кошик.
//
// Правила:
//  - анімація не затримує дію: товар уже в кошику, кошик уже відкривається;
//  - prefers-reduced-motion вимикає рух повністю, а не скорочує його;
//  - без анімаційних API (старий браузер, тести в jsdom) усе працює як раніше.
import { useEffect, useRef, useState } from 'react'
import { addToCart, drawerStore } from './core.js'

// Тривалості — ті самі, що й у CSS (--t-panel, --t-out): панель виїжджає за 300 мс,
// а зникає швидше, за 200 мс — так інтерфейс здається чуйним (Material 3, Apple HIG).
export const DRAWER_MS = 300
export const DRAWER_OUT_MS = 200
const FLIGHT_MS = 500
const EASE = 'cubic-bezier(.2,0,0,1)'

export const reducedMotion = () =>
  typeof window !== 'undefined' && typeof window.matchMedia === 'function' &&
  window.matchMedia('(prefers-reduced-motion: reduce)').matches

/**
 * Тримає діалог змонтованим, поки грає анімація закриття.
 * mounted — рендерити; leaving — уже закривається (вмикає CSS-анімацію виходу).
 */
export function usePresence(open, ms = DRAWER_OUT_MS) {
  const [shown, setShown] = useState(open)
  useEffect(() => {
    if (open) { setShown(true); return }
    if (!shown) return
    const timer = setTimeout(() => setShown(false), reducedMotion() ? 0 : ms)
    return () => clearTimeout(timer)
  }, [open, shown, ms])
  const mounted = open || shown
  return { mounted, leaving: mounted && !open }
}

/** Клас «bump» на ~0,4 с, коли число зростає: лічильник кошика підстрибує. */
export function useBump(value) {
  const previous = useRef(value)
  const [bump, setBump] = useState(false)
  useEffect(() => {
    const grew = value > previous.current
    previous.current = value
    if (!grew || reducedMotion()) return
    setBump(true)
    const timer = setTimeout(() => setBump(false), 400)
    return () => clearTimeout(timer)
  }, [value])
  return bump
}

/** Рядок, що зникає: спершу анімація, потім справжнє видалення. */
export function useLeaving(remove, ms = DRAWER_OUT_MS) {
  const [leaving, setLeaving] = useState(() => new Set())
  const start = (id) => {
    if (reducedMotion()) { remove(id); return }
    setLeaving((s) => new Set(s).add(id))
    setTimeout(() => {
      remove(id)
      setLeaving((s) => { const next = new Set(s); next.delete(id); return next })
    }, ms)
  }
  return [leaving, start]
}

// ------------------------------------------------------------------ політ у кошик

// Останнє додавання: міні-кошик за ним знаходить, звідки летіти й який рядок підсвітити.
let lastAdd = null
export const takeLastAdd = (maxAge = 1500) => {
  const value = lastAdd && Date.now() - lastAdd.at < maxAge ? lastAdd : null
  lastAdd = null
  return value
}

/**
 * Додає товар і відкриває міні-кошик. source — кнопка, на яку натиснули:
 * з її картки (або сторінки товару) береться фото, яке «полетить» у кошик.
 */
export function addAndShow(product, qty = 1, source = null) {
  addToCart(product, qty)
  const scope = source?.closest?.('article, .product-page')
  const photo = scope?.querySelector('.photo')
  const rect = photo?.getBoundingClientRect?.()
  lastAdd = {
    id: product.id, at: Date.now(),
    rect: rect && rect.width > 0 && rect.bottom > 0 && rect.top < window.innerHeight ? rect : null,
    src: photo?.querySelector('img')?.currentSrc || photo?.querySelector('img')?.src || '',
  }
  drawerStore.set(true)
}

/**
 * Летить копія фото від картки до рядка товару в міні-кошику.
 * Стартує, коли панель кошика вже виїхала, і закінчується підсвіткою рядка.
 */
export function flyToLine(add, drawer) {
  if (!add?.rect || !drawer || reducedMotion() || typeof document.body.animate !== 'function') return () => {}
  let clone = null
  const timer = setTimeout(() => {
    const target = drawer.querySelector(`[data-line="${add.id}"] .thumb`)
    if (!target) return
    target.scrollIntoView?.({ block: 'nearest' })
    const to = target.getBoundingClientRect()
    const from = add.rect
    clone = document.createElement(add.src ? 'img' : 'div')
    if (add.src) { clone.src = add.src; clone.alt = '' }
    clone.className = 'fly'
    clone.setAttribute('aria-hidden', 'true')
    Object.assign(clone.style, { left: `${from.left}px`, top: `${from.top}px`, width: `${from.width}px`, height: `${from.height}px` })
    document.body.appendChild(clone)
    const dx = to.left + to.width / 2 - (from.left + from.width / 2)
    const dy = to.top + to.height / 2 - (from.top + from.height / 2)
    const scale = Math.max(0.08, to.width / from.width)
    // Дуга: спершу трохи вгору, потім униз у рядок — рух читається як «кинули в кошик».
    const flight = clone.animate([
      { transform: 'translate(0, 0) scale(1)', opacity: 0.95, borderRadius: '10px' },
      { transform: `translate(${dx * 0.55}px, ${dy * 0.35 - 60}px) scale(${(1 + scale) / 2})`, opacity: 0.9, offset: 0.55 },
      { transform: `translate(${dx}px, ${dy}px) scale(${scale})`, opacity: 0.2, borderRadius: '50%' },
    ], { duration: FLIGHT_MS, easing: EASE, fill: 'forwards' })
    flight.onfinish = () => {
      clone?.remove(); clone = null
      const line = drawer.querySelector(`[data-line="${add.id}"]`)
      line?.classList.remove('landed'); void line?.offsetWidth; line?.classList.add('landed')
    }
  }, DRAWER_MS - 40)
  return () => { clearTimeout(timer); clone?.remove() }
}
