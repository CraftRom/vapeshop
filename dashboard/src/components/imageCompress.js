// Стискання фото в браузері перед завантаженням. Фото з телефона на 6–15 МБ
// раніше впиралось у стелю сервера (8 МБ). Тепер великий кадр зменшується до
// MAX_SIDE по довшій стороні й перекодовується в JPEG: Telegram (бот, розсилки)
// показує JPEG надійніше за WebP, а сайт однаково робить WebP-копії (image_variants).
export const MAX_SIDE = 2000
export const QUALITY = 0.85
// Менші й невеликі за розміром кадри не чіпаємо: повторне стискання лише псує якість.
export const KEEP_BYTES = 900 * 1024

/** Розмір кадру після зменшення, зі збереженням пропорцій. */
export function fitSize(width, height, maxSide = MAX_SIDE) {
  const scale = Math.min(1, maxSide / Math.max(width, height))
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) }
}

async function decode(file) {
  if (typeof createImageBitmap === 'function') {
    try { return await createImageBitmap(file, { imageOrientation: 'from-image' }) } catch { /* fallback нижче */ }
  }
  const url = URL.createObjectURL(file)
  try {
    const img = new Image()
    img.decoding = 'async'
    img.src = url
    await img.decode()
    return img
  } finally { URL.revokeObjectURL(url) }
}

/**
 * Повертає { file, before, after, changed }. GIF (анімація) і вже легкі фото
 * лишаються як є; якщо стиснений файл не менший — теж лишається оригінал.
 */
export async function compressImage(file) {
  const before = file.size
  const same = { file, before, after: before, changed: false }
  if (!file || file.type === 'image/gif' || typeof document === 'undefined') return same
  let image
  try { image = await decode(file) } catch { return same }
  const width = image.width || image.naturalWidth, height = image.height || image.naturalHeight
  if (!width || !height) return same
  if (before <= KEEP_BYTES && Math.max(width, height) <= MAX_SIDE) { image.close?.(); return same }
  const size = fitSize(width, height)
  const canvas = document.createElement('canvas')
  canvas.width = size.width; canvas.height = size.height
  const ctx = canvas.getContext('2d')
  ctx.fillStyle = '#fff' // прозорий PNG у JPEG — на білому, як на сайті
  ctx.fillRect(0, 0, size.width, size.height)
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(image, 0, 0, size.width, size.height)
  image.close?.()
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', QUALITY))
  if (!blob || blob.size >= before) return same
  const name = (file.name || 'photo').replace(/\.[^.]+$/, '') + '.jpg'
  return { file: new File([blob], name, { type: 'image/jpeg', lastModified: Date.now() }), before, after: blob.size, changed: true }
}
