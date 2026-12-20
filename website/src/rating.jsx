// Оцінки товару: зірки, рядок під назвою, завантаження відгуків, «Схожі».
// Легка частина — в основному бандлі; списки й форми відгуків — у growth.jsx (lazy).
import { useEffect, useState } from 'react'
import { api, useLoad } from './core.js'
import { Stars, reviewsWord } from './ui.jsx'

/** Під назвою товару: «★★★★☆ 4,6 · 12 відгуків» з переходом до розділу. */
export function RatingLine({ summary }) {
  if (!summary?.count) return null
  return (
    <a className="rating-line" href="#reviews">
      <Stars value={summary.average} /> <strong>{summary.average.toLocaleString('uk-UA')}</strong>
      <span className="muted">· {summary.count} {reviewsWord(summary.count)}</span>
    </a>
  )
}

export function useReviews(productId) {
  const [extra, setExtra] = useState([])
  const [more, setMore] = useState(null)
  const first = useLoad(() => api(`/api/public/products/${productId}/reviews?limit=5`), [productId])
  useEffect(() => { setExtra([]); setMore(null) }, [productId])
  async function loadMore() {
    const offset = 5 + extra.length
    const page = await api(`/api/public/products/${productId}/reviews?limit=10&offset=${offset}`)
    setExtra((list) => [...list, ...page.items]); setMore(page.has_more)
  }
  const data = first.data
  return { data, items: data ? [...data.items, ...extra] : [], hasMore: more ?? data?.has_more, loadMore }
}

/** Схожі: та сама субкатегорія, далі категорія; ближчі за ціною — першими. */
export function similarProducts(products, p, exclude = [], limit = 4) {
  const price = Number(p.price) || 0
  const score = (x) => (x.subcategory_id && x.subcategory_id === p.subcategory_id ? 0 : 1) * 1e9 + Math.abs((Number(x.price) || 0) - price)
  return products
    .filter((x) => x.id !== p.id && !exclude.includes(x.id) && x.stock > 0 && x.category_id === p.category_id)
    .sort((a, b) => score(a) - score(b))
    .slice(0, limit)
}

