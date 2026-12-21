/** Новорічне оформлення Mini App: ті самі налаштування, що й сайт.
 *
 * Сервер віддає festive у /config (період і вимикач — у панелі, «Сайт»). App лише
 * передає прапорець у Snow.jsx; сам сніг стоїть поруч з <App /> у main.jsx, щоб
 * бути на всіх екранах (каталог, товар, кошик, оформлення), а не лише на одному.
 */
import { readFileSync } from 'node:fs'

let bad = 0
const ok = (cond, label) => {
  if (cond) console.log(`  ✓ ${label}`)
  else { bad += 1; console.log(`  ✗ ${label}`) }
}

const app = readFileSync('src/App.jsx', 'utf8')
const main = readFileSync('src/main.jsx', 'utf8')
const snow = readFileSync('src/Snow.jsx', 'utf8')
const css = readFileSync('src/Snow.css', 'utf8')
const art = readFileSync('src/festiveArt.js', 'utf8')
const backend = readFileSync('../backend/api/routers/shop.py', 'utf8')

ok(/festive: bool = False/.test(backend) && /festive=shop\.festive_now\(\)/.test(backend), '/config віддає festive за налаштуваннями сайту')
ok(/setFestive\(config\?\.festive\)/.test(app), 'App передає прапорець сезону')
ok(/<App \/>\s*<Snow \/>/.test(main), 'сніг поруч з App — на всіх екранах')
ok(/className="snow" aria-hidden="true"/.test(snow), 'сніг прихований від читачів екрана')
ok(/const show = festive && !reduced && !off/.test(snow) && /if \(!show\) return null/.test(snow), 'поза сезоном і при «менше анімації» сніг не падає')
ok(/function useFalling/.test(snow) && /flake\.animate\(/.test(snow) && !/@keyframes snow-(fall|sway)/.test(css), 'сніг падає через Web Animations API, а не CSS-keyframes зі змінними (не гальмує відгук)')
ok(/pointerType !== 'mouse'/.test(snow), 'сніжок під мишкою — лише для миші')
ok(/'--fade': `\$\{Math\.round\(rnd\(40, 60\)\)\}%`/.test(snow), 'сніжинка тане з 40–60 % висоти кнопки')
ok(/transparent 90%\)/.test(css), '…і зникає на 90 %')
ok(/\.festive :is\(\.primary, \.secondary, \.bar > button, \.cart-remove, \.category-tile\)::before/.test(css) && /\.store-card-media::after/.test(css), 'сніг на кнопках («Оформити», «Видалити»), плитках категорій і фото товарів')
ok(/var\(--radius-sm\)/.test(css) && /--snow-r: 14px/.test(css), 'сніг повторює заокруглення кнопок і фото')
ok(/\.festive :is\(\.primary, \.bar > button\)::after/.test(css) && /--snow-ball/.test(art), 'кулька на головних кнопках і «Оформити»')
ok(!/data:image/.test(css), 'малюнки не в CSS — лише в сезон через змінні')
ok(/@media \(prefers-reduced-motion: reduce\) \{ \.snow, \.btn-flurry \{ display: none; \} \}/.test(css), 'reduced motion вимикає сніг')
ok(/\.snow \{[^}]*z-index: 25;/.test(css), 'сніг під шторками й діалогами (z-index 30+)')
ok(/\.snow \{[^}]*height: 60vh;[^}]*mask-image: linear-gradient\(to bottom, #000 66\.6%, transparent 100%\)/.test(css), 'сніг лише вгорі: повністю до 40 %, тане до 60 % висоти')

const profile = readFileSync('src/screens/Profile.jsx', 'utf8')
ok(/<SnowToggle \/>/.test(profile) && /export function SnowToggle/.test(snow) && /localStorage\.setItem\(KEY, 'off'\)/.test(snow), 'сніг можна вимкнути в профілі (WCAG 2.2.2), вибір памʼятається')
ok(/animation: ball-settle/.test(css) && !/infinite alternate;\s*\}\s*\/\* Місце/.test(css), 'кулька затухаючи гойднеться й завмирає, а не хитається безкінечно')

if (bad) { console.log(`✗ festive: ${bad}`); process.exit(1) }
console.log('✓ festive')
