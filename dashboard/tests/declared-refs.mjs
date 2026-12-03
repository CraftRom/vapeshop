// Регресія: ідентифікатори, які використовувались, але не були оголошені.
// Збірка Vite такого не ловить — помилка зʼявлялась лише при натисканні.
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'

const order = readFileSync(new URL('../src/pages/OrderPage.jsx', import.meta.url), 'utf8')
const start = order.indexOf('function CrmEditPanel(')
const panel = order.slice(start, order.indexOf('\nfunction ', start + 10))
assert.ok(start > 0, 'CrmEditPanel exists')
assert.match(panel, /const busyRef = useRef\(false\)/, 'CrmEditPanel declares busyRef: saving to the CRM must not throw')

const operators = readFileSync(new URL('../src/pages/Operators.jsx', import.meta.url), 'utf8')
assert.ok(!operators.includes('roleChange(') || /function roleChange\(|import \{[^}]*roleChange/.test(operators),
  'roleChange is defined where the role-change notice uses it')
console.log('DECLARED REFS: 3/3')
