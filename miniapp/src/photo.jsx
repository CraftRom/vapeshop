/** Фото товару.
 *
 * Винесене окремо, бо потрібне і в списку, і на сторінці товару. Логіка
 * тут не декоративна: photo_url показуємо напряму, а фото, завантажене
 * через бота, тягнемо з нашого проксі — той запит потребує підпису, тож
 * просто підставити адресу в src не можна.
 */
import { useEffect, useRef, useState } from 'react'

import { api } from './api'
import { clientLog } from './logger'
import { createPhotoCache } from './photoCache'

// WebP-копії фото з /media/ (бекенд image_variants): телефон бере найменшу,
// що вміщується, а не багатомегабайтний оригінал для кожної картки.
// Картці й мініатюрі 1600 px не потрібні: на iPhone (DPR 3) srcset обирав
// найбільшу копію для кожної картки, і вебвікно Telegram, декодуючи десятки
// таких фото разом, відкидало частину з них («render_failed» пачками по 6).
const WIDTHS = [320, 640, 960, 1600]
const LIMITS = { 'detail-image': 1600, 'detail-thumbnail-image': 320, 'store-card-image': 640 }
const SIZES = { 'detail-image': '100vw', 'detail-thumbnail-image': '80px', 'store-card-image': '50vw' }
const MEDIA = /^\/media\/((?:(?:products|categories|blog|broadcasts|promo|site|other)\/)?[A-Za-z0-9_-]+\.(?:png|jpe?g|webp|gif))$/i

export function responsive(src, className = '') {
  const media = String(src || '').match(MEDIA)
  if (!media) return { src }
  const base = '/api/public/media/' + media[1]
  const limit = LIMITS[className] || 960
  const widths = WIDTHS.filter((w) => w <= limit)
  return {
    src: `${base}?w=${Math.min(640, limit)}`,
    srcSet: widths.map((w) => `${base}?w=${w} ${w}w`).join(', '),
    sizes: SIZES[className] || '50vw',
  }
}

/** Друга спроба після помилки: одна невелика копія без srcset і з іншою
 * адресою, щоб WebKit не взяв той самий зіпсований запис із кешу. */
export function retrySource(src, width = 640) {
  const media = String(src || '').match(MEDIA)
  if (media) return `/api/public/media/${media[1]}?w=${width}&retry=1`
  if (/^blob:/.test(String(src || ''))) return src
  return String(src || '') + (String(src || '').includes('?') ? '&' : '?') + 'retry=1'
}

export const RETRY_DELAY_MS = 700

// Старий каталог може ще вказувати на файл з кореня до перенесення в папку.
// Беремо адресу лише з картки цього ж товару, без пошуку за схожим імʼям.
async function freshPhoto(src, id) {
  const media = String(src).match(MEDIA)
  if (!id || !media || media[1].includes('/')) return src
  try {
    const product = await api.product(id)
    if (product?.id === id && MEDIA.test(product.photo_url)) return product.photo_url
  } catch {
    // Остання спроба зі старою адресою залишається доступною.
  }
  return src
}

/** Адреса для журналу: наші шляхи повністю, чужі — без параметрів (підписи). */
function logSource(src) {
  const value = String(src || '')
  if (value.startsWith('blob:')) return 'blob'
  try {
    const url = new URL(value, window.location.href)
    return url.origin === window.location.origin ? url.pathname + url.search : url.origin + url.pathname
  } catch {
    return value.slice(0, 160)
  }
}

const photoCache = createPhotoCache(id => api.productPhoto(id), url => URL.revokeObjectURL(url))

export function Photo({ product, className = 'product-photo', loading = 'lazy' }) {
  const [blobUrl, setBlobUrl] = useState(null)
  const [failed, setFailed] = useState(false)
  const [attempt, setAttempt] = useState(0)
  const retryTimer = useRef(null)
  const [replacement, setReplacement] = useState(null)

  useEffect(() => () => {
    clearTimeout(retryTimer.current)
    retryTimer.current = null
  }, [product.id, product.photo_url, product.has_photo])

  useEffect(() => {
    setBlobUrl(null)
    setFailed(false)
    setAttempt(0)
    setReplacement(null)
    // has_photo приходить із ProductOut. Без цієї перевірки кожен товар без
    // картинки робив зайвий GET /photo → 404, що засмічувало мережу й журнал.
    if (product.photo_url || !product.has_photo) return undefined
    let cancelled = false
    const image = photoCache.acquire(product.id)
    image.promise
      .then((url) => {
        if (!cancelled) setBlobUrl(url)
      })
      .catch((err) => {
        if (cancelled) return
        setFailed(true)
        clientLog('storefront.photo.failed', {
          level: 'warning',
          message: 'Не вдалося завантажити фото товару',
          productId: product.id,
          status: Number.isFinite(Number(err?.status)) ? Number(err.status) : null,
          errorName: err?.name || '',
          once: `photo-${product.id}`,
        })
      })

    return () => {
      cancelled = true
      image.release()
    }
  }, [product.id, product.photo_url, product.has_photo])

  if (!product.has_photo && !product.photo_url) return null
  const src = replacement || product.photo_url || blobUrl
  if (failed) return null
  if (!src) return <div className={`${className} skeleton`} />

  const attrs = attempt === 0
    ? (product.photo_url ? responsive(src, className) : { src })
    : { src: className === 'store-card-image' ? retrySource(src, 320) : retrySource(src) }
  return (
    <img
      key={attempt}
      className={className}
      {...attrs}
      alt={product.image_alt || product.name}
      loading={attempt === 0 ? loading : 'eager'}
      referrerPolicy="no-referrer"
      decoding="async"
      onError={(event) => {
        if (attempt === 0) {
          // Перша помилка на iOS здебільшого тимчасова: пробуємо ще раз
          // меншою копією, а не ховаємо фото одразу.
          if (retryTimer.current !== null) return
          const timer = setTimeout(async () => {
            const fresh = await freshPhoto(src, product.id)
            if (retryTimer.current !== timer) return
            setReplacement(fresh)
            setAttempt(1)
          }, RETRY_DELAY_MS + Math.random() * 400)
          retryTimer.current = timer
          return
        }
        setFailed(true)
        clientLog('storefront.photo.render_failed', {
          level: 'warning', message: 'Браузер не зміг показати фото товару',
          productId: product.id, once: `photo-render-${product.id}`,
          src: logSource(event?.currentTarget?.currentSrc || attrs.src),
          className, attempts: attempt + 1,
        })
      }}
    />
  )
}
