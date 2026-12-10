// Стандарт артикула ELF-ГГГГ-НННННН-К — та сама логіка, що в
// backend/shop/services/sku.py. Потрібна панелі, щоб розшифрувати артикул
// просто в інструкції, без запиту на сервер.

const LOOSE = /^ELF[\s_-]*(\d{4})[\s_-]*(\d{6,9})[\s_-]*(\d)$/i

/** GS1 mod-10: вага 3 у крайньої правої цифри, далі 1, 3, 1… */
export function checkDigit(digits) {
  let total = 0
  ;[...String(digits)].reverse().forEach((d, i) => { total += Number(d) * (i % 2 === 0 ? 3 : 1) })
  return (10 - (total % 10)) % 10
}

/** Розбирає артикул. null — це не стандарт ELF-ГГГГ-НННННН-К. */
export function decodeSku(value) {
  const match = LOOSE.exec(String(value || '').trim())
  if (!match) return null
  const [, group, number, digit] = match
  const expected = checkDigit(group + number)
  return {
    canonical: `ELF-${group}-${number}-${digit}`,
    group, number, digit: Number(digit),
    groupId: Number(group), productId: Number(number),
    valid: expected === Number(digit), expected,
  }
}
