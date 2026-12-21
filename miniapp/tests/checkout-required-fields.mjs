import fs from 'node:fs'

const checkout = fs.readFileSync(new URL('../src/screens/Checkout.jsx', import.meta.url), 'utf8').replace(/\r\n/g, '\n')
const styles = fs.readFileSync(new URL('../src/styles.css', import.meta.url), 'utf8')

// Етап 4 аудиту оформлення: позначаємо лише необовʼязкові поля, як на сайті.
// Обовʼязковість передають aria-required і помилки під полем, а не значок біля кожного.
const tests = [
  ['requirement marks only optional fields', checkout.includes('function Requirement() {') && checkout.includes('field-requirement optional') && !checkout.includes('field-requirement required')],
  ['no required legend before form', !checkout.includes('checkout-required-legend')],
  ['required fields have no marker', ['Прізвище', 'Імʼя', 'Телефон', 'Населений пункт'].every((label) => checkout.includes(`<span>${label}</span></label>`))],
  ['section titles have no marker', ['Отримувач', 'Доставка', 'Оплата'].every((label) => checkout.includes(`<span>${label}</span></h2>`))],
  ['delivery address still required for assistive tech', /<Field id="address" required aria-required="true"/.test(checkout)],
  ['patronymic optional', checkout.includes('<span>По батькові</span><Requirement />')],
  ['apartment optional', checkout.includes('htmlFor="apartment"><span>Квартира</span><Requirement />')],
  ['promo optional', checkout.includes('htmlFor="promo"><span>Промокод</span><Requirement />')],
  ['comment optional', checkout.includes('<span>Коментар</span><Requirement />')],
  ['native required attrs exist', (checkout.match(/aria-required="true"/g) || []).length >= 5],
  ['optional style exists, required style removed', styles.includes('.field-requirement.optional') && !styles.includes('.field-requirement.required') && !styles.includes('.checkout-required-legend')],
]
let ok = 0
for (const [name, pass] of tests) {
  console.log(`${pass ? '✓' : '✗'} ${name}`)
  if (pass) ok++
}
console.log(`CHECKOUT REQUIRED: ${ok}/${tests.length}`)
if (ok !== tests.length) process.exit(1)
