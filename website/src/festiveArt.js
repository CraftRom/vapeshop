// Малюнки новорічного оформлення (Snow.jsx ставить їх CSS-змінними на <html>, лише в сезон).
// Тримаємо їх у JS, а не в Snow.css: стилі першого завантаження мають бюджет 8 kB,
// а ці картинки потрібні лише кілька тижнів на рік.

const svg = (body, box, extra = '') => `url("data:image/svg+xml,${encodeURIComponent(
  `<svg xmlns='http://www.w3.org/2000/svg' viewBox='${box}' ${extra}>${body}</svg>`)}")`

// Нижній край снігу на кнопці: хвиляста лінія з бурульками; плитка 64×18 безшовна.
const EDGE = '9 C6 10.2 9 8.4 13 9.6 S18 13.8 20.5 12.6 23 9 28 9.6 34 11.2 38 10.2 43 8.4 47 9.2 49.5 15.5 52 14.6 54 10 58 9.2 62 9 64 9'
const capArt = (mid, low, line) => svg(
  `<defs><linearGradient id='g' x2='0' y2='1'><stop offset='.3' stop-color='#fff'/><stop offset='.7' stop-color='${mid}'/><stop offset='1' stop-color='${low}'/></linearGradient></defs>`
  + `<path d='M0 0L0 ${EDGE} L64 0Z' fill='url(#g)'/><path d='M0 ${EDGE}' fill='none' stroke='${line}' stroke-width='.9'/>`,
  '0 0 64 18', "width='64' height='18'")
// На темній головній кнопці — обʼємна шапка з холодною тінню.
const cap = capArt('#f1f6fb', '#d3e1ef', '#adc3da')
// На білих кнопках та сама тінь читалася як сірий бруд: тут тінь і контур ледь помітні.
const capLight = capArt('#f7fafd', '#e6eef6', '#c6d6e6')

// Замет над підвалом: плитка 240×22 повторюється вшир. Контур — лише по верхній хвилі
// (окремий відкритий шлях): контур замкненої фігури малював би вертикальні риски на краях
// плитки, і на кожному стику повтору було б видно шов.
const WAVE = 'M0 15C14 9 26 7 40 10 54 4 76 3 92 9 104 6 118 6 128 11 144 3 170 2 186 9 200 5 222 6 240 15'
const drift = svg(
  `<path d='${WAVE}V22H0Z' fill='#fff'/><path d='${WAVE}' fill='none' stroke='#bccee1' stroke-width='1' vector-effect='non-scaling-stroke'/>`,
  '0 0 240 22', "preserveAspectRatio='none'")

// Ялинкова кулька на нитці: нитка виходить з-під снігу, вушко й рифлений тримач
// сидять на кульці (тримач трохи заходить на неї), на склі — відблиск і рефлекс знизу.
const ball = svg(
  "<defs><radialGradient id='b' cx='.36' cy='.32' r='.75'><stop offset='0' stop-color='#ff8a90'/><stop offset='.3' stop-color='#e0303c'/><stop offset='.75' stop-color='#a3141f'/><stop offset='1' stop-color='#6a0a12'/></radialGradient>"
  + "<linearGradient id='c' x2='1'><stop offset='0' stop-color='#8c6418'/><stop offset='.45' stop-color='#f6dc8c'/><stop offset='1' stop-color='#9a6e1c'/></linearGradient></defs>"
  + "<path d='M8 0V8.6' stroke='#9fb3c8' stroke-width='.7'/><circle cx='8' cy='9.5' r='1.3' fill='none' stroke='#c9a13f' stroke-width='.8'/>"
  + "<circle cx='8' cy='20.6' r='7.4' fill='url(#b)'/>"
  + "<ellipse cx='10.6' cy='25' rx='2.6' ry='1.3' transform='rotate(-30 10.6 25)' fill='#ff8f96' fill-opacity='.35'/>"
  + "<ellipse cx='5.4' cy='17.6' rx='2' ry='1.2' transform='rotate(-35 5.4 17.6)' fill='#fff' fill-opacity='.85'/>"
  + "<rect x='5.3' y='10.4' width='5.4' height='4.1' rx='.9' fill='url(#c)'/><path d='M6.6 10.8v3.3M8 10.8v3.3M9.4 10.8v3.3' stroke='#7a5512' stroke-opacity='.45' stroke-width='.45'/>",
  '0 0 16 30')

// Сніжинка для нижньої навігації: шість променів з гілочками, холодний блакитно-сірий —
// видно на білому, але тихо.
const flake = svg(
  "<g stroke='#8fa9c4' stroke-width='1.1' stroke-linecap='round' fill='none'>"
  + [0, 60, 120].map((a) => `<path transform='rotate(${a} 6 6)' d='M6 .8V11.2M4.4 2.2 6 3.6 7.6 2.2M4.4 9.8 6 8.4 7.6 9.8'/>`).join('')
  + '</g>',
  '0 0 12 12')

/** CSS-змінні для Snow.css. */
export const FESTIVE_ART = { '--snow-cap': cap, '--snow-cap-light': capLight, '--snow-drift': drift, '--snow-ball': ball, '--snow-flake': flake }
