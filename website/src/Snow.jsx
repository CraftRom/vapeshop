import { useMemo, useRef, useState, useEffect, useSyncExternalStore } from 'react'
import { useConfig } from './core.js'
import { FESTIVE_ART } from './festiveArt.js'
import './Snow.css'

const REDUCED = '(prefers-reduced-motion: reduce)'
const KEY = 'vapora.snow'

// Вимикач снігу (WCAG 2.2.2: рух, що триває довше 5 с, можна зупинити). Вибір
// відвідувача памʼятаємо в браузері; шапки снігу на кнопках лишаються — вони не рухаються.
const listeners = new Set()
const readOff = () => { try { return localStorage.getItem(KEY) === 'off' } catch { return false } }
export const snowOff = {
  get: readOff,
  set(off) {
    try { off ? localStorage.setItem(KEY, 'off') : localStorage.removeItem(KEY) } catch { /* приватний режим */ }
    listeners.forEach((fn) => fn())
  },
  subscribe(fn) { listeners.add(fn); return () => listeners.delete(fn) },
}
const useSnowOff = () => useSyncExternalStore(snowOff.subscribe, snowOff.get, () => false)

function useMedia(query) {
  const [matches, setMatches] = useState(() => typeof window !== 'undefined' && !!window.matchMedia?.(query).matches)
  useEffect(() => {
    const list = window.matchMedia?.(query)
    if (!list) return undefined
    const update = () => setMatches(list.matches)
    list.addEventListener?.('change', update)
    return () => list.removeEventListener?.('change', update)
  }, [query])
  return matches
}

/**
 * Сніг падає через Web Animations API з готовими числами, а не через CSS @keyframes зі
 * змінними (var(--drift) тощо): такі keyframes Chrome перераховує в основному потоці
 * кожного кадру, і на слабкому телефоні це сповільнювало відгук на дотик. Погойдування —
 * на справжньому елементі <b>, а не на ::before: анімація псевдоелемента теж не йде
 * повністю на композитор. Параметри — ті самі CSS-змінні в style кожної сніжинки.
 */
function useFalling(layer, flakes, show) {
  useEffect(() => {
    if (!show) return undefined
    const running = []
    layer.current?.querySelectorAll(':scope > i').forEach((flake, i) => {
      const f = flakes[i]
      const disk = flake.firstElementChild
      if (!f || !disk || typeof flake.animate !== 'function') return
      const loop = { delay: parseFloat(f['--delay']) * 1000, iterations: Infinity }
      running.push(flake.animate(
        [{ transform: 'translate3d(0, 0, 0)' }, { transform: `translate3d(${f['--drift']}, calc(60vh + 24px), 0)` }],
        { ...loop, duration: parseFloat(f['--duration']) * 1000, easing: 'linear' }))
      const amp = f['--amp']
      running.push(disk.animate(
        [{ transform: `translate3d(-${amp}, 0, 0) scale(.94)` }, { transform: 'translate3d(0, 0, 0) scale(1.04)' }, { transform: `translate3d(${amp}, 0, 0) scale(.94)` }],
        { ...loop, duration: parseFloat(f['--sway']) * 1000, direction: 'alternate', easing: 'ease-in-out' }))
    })
    return () => running.forEach((animation) => animation.cancel())
  }, [layer, flakes, show])
}

/**
 * Новорічне оформлення: сніг, шапки снігу на кнопках і картках, кульки на
 * головних кнопках, замет над підвалом. Період і вимикач — у панелі («Сайт»); чи зараз сезон,
 * вирішує сервер (site-config.festive) за часом магазину.
 * Сніг — лише transform (композитинг, без перерахунку макета), кліки
 * проходять крізь шар, а відвідувачам з «менше анімації» він не падає.
 * Сайт світлий: білому снігу в Snow.css додано блакитно-сірий контур.
 */
export function Snow() {
  const config = useConfig()
  const reduced = useMedia(REDUCED)
  const narrow = useMedia('(max-width: 560px)')
  const count = narrow ? 28 : 55
  const flakes = useMemo(() => Array.from({ length: count }, (_, i) => {
    // Глибина 0…1: дальні сніжинки дрібні, повільні й прозорі, ближні — більші й швидші.
    const depth = Math.random() ** 1.6
    // Шлях — 60 % висоти екрана, тож і падіння коротше: 5–12 с.
    const duration = 10 - depth * 5 + Math.random() * 2
    return {
      '--x': `${(i + Math.random()) * (100 / count)}vw`,
      // Розмір — у «одиницях сніжинки» (--flake у CSS залежить від розміру екрана).
      '--k': (1 + depth * 2.6).toFixed(2),
      '--drift': `${Math.round(Math.random() * 40 - 14)}px`,
      '--amp': `${(5 + depth * 14).toFixed(0)}px`,
      '--sway': `${(2.2 + Math.random() * 2.2).toFixed(1)}s`,
      '--opacity': (0.6 + depth * 0.4).toFixed(2),
      '--duration': `${duration.toFixed(1)}s`,
      // Відʼємна затримка: сніг уже йде, а не починається з порожнього екрана.
      '--delay': `${(-Math.random() * duration).toFixed(1)}s`,
    }
  }), [count])
  const festive = Boolean(config.data?.festive)
  const off = useSnowOff()
  useEffect(() => {
    document.documentElement.classList.toggle('snow-off', festive && off)
    return () => document.documentElement.classList.remove('snow-off')
  }, [festive, off])
  // Шапки снігу й кульки на кнопках (Snow.css) — статичні, тож лишаються і при «менше анімації».
  useEffect(() => {
    const root = document.documentElement
    root.classList.toggle('festive', festive)
    for (const [name, value] of Object.entries(FESTIVE_ART)) {
      if (festive) root.style.setProperty(name, value)
      else root.style.removeProperty(name)
    }
    return () => {
      root.classList.remove('festive')
      for (const name of Object.keys(FESTIVE_ART)) root.style.removeProperty(name)
    }
  }, [festive])
  const layer = useRef(null)
  const show = festive && !reduced && !off
  useFalling(layer, flakes, show)
  if (!show) return null
  return <>
    <div className="snow" aria-hidden="true" ref={layer}>{flakes.map((style, i) => <i key={i} style={style}><b /></i>)}</div>
    <ButtonFlurry />
  </>
}

/** Кнопка в підвалі «Вимкнути сніг / Увімкнути сніг» — лише в сезон і коли сніг узагалі рухається. */
export function SnowToggle() {
  const config = useConfig()
  const reduced = useMedia(REDUCED)
  const off = useSnowOff()
  if (!config.data?.festive || reduced) return null
  return <button type="button" className="link-btn muted snow-toggle" onClick={() => snowOff.set(!off)}>
    {off ? 'Увімкнути сніг' : 'Вимкнути сніг'}
  </button>
}

const rnd = (min, max) => min + Math.random() * (max - min)

/** Сніжинки для кнопки шириною width: рідко (≈ одна на 16px), кожна зі своєю межею зникання. */
export function flurryFlakes(width) {
  const count = Math.max(4, Math.min(16, Math.round(width / 16)))
  return Array.from({ length: count }, (_, i) => {
    const duration = rnd(1.5, 2.6)
    return {
      '--x': `${((i + Math.random()) * 100 / count).toFixed(1)}%`,
      '--size': `${rnd(1.6, 2.8).toFixed(1)}px`,
      '--drift': `${Math.round(rnd(-6, 6))}px`,
      // Звідки сніжинка починає ставати прозорою: випадково з 40–60 % висоти кнопки.
      '--fade': `${Math.round(rnd(40, 60))}%`,
      '--duration': `${duration.toFixed(2)}s`,
      '--delay': `${rnd(0, duration).toFixed(2)}s`,
    }
  })
}

/**
 * Під мишкою з-під шапки снігу на кнопці сиплеться дрібний сніжок. Окремий шар над кнопкою
 * (position: fixed за її межами й заокругленням), тож розмітку React-кнопок не чіпаємо.
 * Лише миша: на дотику «наведення» немає. Прокрутка прибирає шар.
 */
function ButtonFlurry() {
  const [target, setTarget] = useState(null)
  useEffect(() => {
    const over = (event) => {
      if (event.pointerType && event.pointerType !== 'mouse') return
      const button = event.target.closest?.('.btn')
      if (!button || button.disabled || button.classList.contains('disabled')) return
      setTarget((current) => current?.button === button ? current : { button })
    }
    const out = (event) => {
      setTarget((current) => current && !current.button.contains(event.relatedTarget) && event.target.closest?.('.btn') === current.button ? null : current)
    }
    const clear = () => setTarget(null)
    document.addEventListener('pointerover', over)
    document.addEventListener('pointerout', out)
    window.addEventListener('scroll', clear, { capture: true, passive: true })
    window.addEventListener('resize', clear)
    return () => {
      document.removeEventListener('pointerover', over)
      document.removeEventListener('pointerout', out)
      window.removeEventListener('scroll', clear, { capture: true })
      window.removeEventListener('resize', clear)
    }
  }, [])
  const layout = useMemo(() => {
    if (!target?.button.isConnected) return null
    const box = target.button.getBoundingClientRect()
    if (!box.width || !box.height) return null
    return {
      dark: target.button.classList.contains('primary'),
      style: { left: box.left, top: box.top, width: box.width, height: box.height, borderRadius: getComputedStyle(target.button).borderRadius, '--h': `${box.height}px` },
      flakes: flurryFlakes(box.width),
    }
  }, [target])
  if (!layout) return null
  return (
    <div className={layout.dark ? 'btn-flurry dark' : 'btn-flurry'} aria-hidden="true" style={layout.style}>
      {layout.flakes.map((style, i) => <span key={i} style={style}><i /></span>)}
    </div>
  )
}
