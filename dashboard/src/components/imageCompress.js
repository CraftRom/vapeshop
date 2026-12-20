// Підготовка фото в браузері перед завантаженням — без втрати якості.
//
// Головне стискання робить сервер (backend/shop/services/image_optimize.py):
// він підбирає найменший JPEG, що тримає PSNR ≥ 42 дБ відносно оригіналу,
// а прозорі зображення стискає без втрат. Браузер лише не дає завантажувати
// зайве: кадр більший за MAX_SIDE зменшується до MAX_SIDE (стільки ж лишив би
// і сервер) з високою якістю, а все, що вже в межах, іде як є — без
// повторного перекодування, яке з'їдало б якість двічі.
export const MAX_SIDE = 2560
export const QUALITY = 0.95
// Стеля сервера. Фото в межах MAX_SIDE, але важче за неї (рідко: RAW-подібні
// JPEG із камер) — перекодовується з тією ж високою якістю.
export const SERVER_LIMIT = 8 * 1024 * 1024

/** Розмір кадру після зменшення, зі збереженням пропорцій. */
export function fitSize(width, height, maxSide = MAX_SIDE) {
  const scale = Math.min(1, maxSide / Math.max(width, height))
  return { width: Math.max(1, Math.round(width * scale)), height: Math.max(1, Math.round(height * scale)) }
}

/** Чи треба взагалі чіпати файл у браузері. */
export function needsWork({ size, width, height, type }) {
  if (type === 'image/gif') return false
  return Math.max(width, height) > MAX_SIDE || size > SERVER_LIMIT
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
 * Повертає { file, before, after, changed }. GIF (анімація) і фото в межах
 * 2560 px / 8 МБ ідуть без змін. PNG лишається PNG (прозорість), решта — JPEG 95 %.
 */
export async function compressImage(file) {
  const before = file.size
  const same = { file, before, after: before, changed: false }
  if (!file || file.type === 'image/gif' || typeof document === 'undefined') return same
  let image
  try { image = await decode(file) } catch { return same }
  const width = image.width || image.naturalWidth, height = image.height || image.naturalHeight
  if (!width || !height || !needsWork({ size: before, width, height, type: file.type })) { image.close?.(); return same }
  const size = fitSize(width, height)
  const canvas = document.createElement('canvas')
  canvas.width = size.width; canvas.height = size.height
  const ctx = canvas.getContext('2d')
  const png = file.type === 'image/png'
  if (!png) { ctx.fillStyle = '#fff'; ctx.fillRect(0, 0, size.width, size.height) }
  ctx.imageSmoothingQuality = 'high'
  ctx.drawImage(image, 0, 0, size.width, size.height)
  image.close?.()
  const type = png ? 'image/png' : 'image/jpeg'
  const blob = await new Promise((resolve) => canvas.toBlob(resolve, type, png ? undefined : QUALITY))
  if (!blob || (blob.size >= before && Math.max(width, height) <= MAX_SIDE)) return same
  const name = (file.name || 'photo').replace(/\.[^.]+$/, '') + (png ? '.png' : '.jpg')
  return { file: new File([blob], name, { type, lastModified: Date.now() }), before, after: blob.size, changed: true }
}
