import { useMemo, useState, useEffect } from 'react'
import { useConfig } from './core.js'
import './Snow.css'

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
    const duration = 17 - depth * 9 + Math.random() * 3
    return {
      '--x': `${(i + Math.random()) * (100 / count)}vw`,
      '--size': `${(2.5 + depth * 7.5).toFixed(1)}px`,
      '--drift': `${Math.round(Math.random() * 60 - 20)}px`,
      '--amp': `${(6 + depth * 18).toFixed(0)}px`,
      '--sway': `${(2.4 + Math.random() * 2.6).toFixed(1)}s`,
      '--opacity': (0.55 + depth * 0.45).toFixed(2),
      '--duration': `${duration.toFixed(1)}s`,
      // Відʼємна затримка: сніг уже йде, а не починається з порожнього екрана.
      '--delay': `${(-Math.random() * duration).toFixed(1)}s`,
    }
  }), [count])
  const festive = Boolean(config.data?.festive)
  // Шапки снігу й кульки на кнопках (Snow.css) — статичні, тож лишаються і при «менше анімації».
  useEffect(() => {
    document.documentElement.classList.toggle('festive', festive)
    return () => document.documentElement.classList.remove('festive')
  }, [festive])
  if (!festive || reduced) return null
  return <div className="snow" aria-hidden="true">{flakes.map((style, i) => <i key={i} style={style} />)}</div>
}
