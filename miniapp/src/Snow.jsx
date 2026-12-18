import { useEffect, useMemo, useState, useSyncExternalStore } from 'react'
import { FESTIVE_ART } from './festiveArt.js'
import './Snow.css'

/*
 * Новорічне оформлення Mini App — те саме, що на сайті (website/src/Snow.jsx):
 * сніг, сніг на кнопках і фото товарів, кулька на головних кнопках, сніжок під
 * мишкою. Вмикається тими самими налаштуваннями панелі («Сайт» → новорічний ефект
 * і період); чи зараз сезон, вирішує сервер (/config → festive) за часом магазину.
 *
 * App.jsx має багато окремих екранів (кошик, оформлення, товар…), тож сніг не
 * вставляється в кожен: App лише повідомляє setFestive(), а <Snow /> стоїть поруч
 * з <App /> у main.jsx.
 */
let festiveNow = false
const listeners = new Set()
export function setFestive(value) {
  const next = Boolean(value)
  if (next === festiveNow) return
  festiveNow = next
  listeners.forEach((listener) => listener())
}
const subscribe = (listener) => { listeners.add(listener); return () => listeners.delete(listener) }
const readFestive = () => festiveNow

const REDUCED = '(prefers-reduced-motion: reduce)'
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

export function Snow() {
  const festive = useSyncExternalStore(subscribe, readFestive, readFestive)
  const reduced = useMedia(REDUCED)
  // Mini App — це телефон: сніжинок менше, ніж на широкому сайті.
  const count = 30
  const flakes = useMemo(() => Array.from({ length: count }, (_, i) => {
    const depth = Math.random() ** 1.6
    const duration = 17 - depth * 9 + Math.random() * 3
    return {
      '--x': `${(i + Math.random()) * (100 / count)}vw`,
      '--size': `${(2.5 + depth * 7.5).toFixed(1)}px`,
      '--drift': `${Math.round(Math.random() * 60 - 20)}px`,
      '--amp': `${(6 + depth * 18).toFixed(0)}px`,
      '--sway': `${(2.4 + Math.random() * 2.6).toFixed(1)}s`,
      '--opacity': (0.55 + depth * 0.45).toFixed(2),
      '--duration': `${duration.toFixed(1)}s`,
      '--delay': `${(-Math.random() * duration).toFixed(1)}s`,
    }
  }), [])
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
  if (!festive || reduced) return null
  return <>
    <div className="snow" aria-hidden="true">{flakes.map((style, i) => <i key={i} style={style} />)}</div>
    <ButtonFlurry />
  </>
}

const BUTTONS = '.primary, .secondary'
const rnd = (min, max) => min + Math.random() * (max - min)

/** Сніжинки для кнопки шириною width: рідко (≈ одна на 16px), кожна зі своєю межею зникання 40–60 %. */
export function flurryFlakes(width) {
  const count = Math.max(4, Math.min(16, Math.round(width / 16)))
  return Array.from({ length: count }, (_, i) => {
    const duration = rnd(1.5, 2.6)
    return {
      '--x': `${((i + Math.random()) * 100 / count).toFixed(1)}%`,
      '--size': `${rnd(1.6, 2.8).toFixed(1)}px`,
      '--drift': `${Math.round(rnd(-6, 6))}px`,
      '--fade': `${Math.round(rnd(40, 60))}%`,
      '--duration': `${duration.toFixed(2)}s`,
      '--delay': `${rnd(0, duration).toFixed(2)}s`,
    }
  })
}

/** Під мишкою (Telegram Desktop) з-під снігу на кнопці сиплеться дрібний сніжок. На дотику наведення немає. */
function ButtonFlurry() {
  const [target, setTarget] = useState(null)
  useEffect(() => {
    const over = (event) => {
      if (event.pointerType && event.pointerType !== 'mouse') return
      const button = event.target.closest?.(BUTTONS)
      if (!button || button.disabled) return
      setTarget((current) => current?.button === button ? current : { button })
    }
    const out = (event) => {
      setTarget((current) => current && !current.button.contains(event.relatedTarget) && event.target.closest?.(BUTTONS) === current.button ? null : current)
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
    // Світлі сніжинки — на фіолетовій кнопці й на будь-якій кнопці темної теми.
    const dark = target.button.classList.contains('primary') || document.documentElement.dataset.scheme !== 'light'
    return {
      dark,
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
