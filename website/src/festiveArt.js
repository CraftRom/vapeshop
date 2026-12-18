// Малюнки новорічного оформлення (Snow.jsx ставить їх CSS-змінними на <html>, лише в сезон).
// Тримаємо їх у JS, а не в Snow.css: стилі першого завантаження мають бюджет 8 kB,
// а ці картинки потрібні лише кілька тижнів на рік.

const svg = (body, box, extra = '') => `url("data:image/svg+xml,${encodeURIComponent(
  `<svg xmlns='http://www.w3.org/2000/svg' viewBox='${box}' ${extra}>${body}</svg>`)}")`

// Нижній край снігу на кнопці: хвиляста лінія з бурульками; плитка 64×18 безшовна.
const EDGE = '9 C6 10.2 9 8.4 13 9.6 S18 13.8 20.5 12.6 23 9 28 9.6 34 11.2 38 10.2 43 8.4 47 9.2 49.5 15.5 52 14.6 54 10 58 9.2 62 9 64 9'
const cap = svg(
  "<defs><linearGradient id='g' x2='0' y2='1'><stop offset='.3' stop-color='#fff'/><stop offset='.7' stop-color='#f1f6fb'/><stop offset='1' stop-color='#d3e1ef'/></linearGradient></defs>"
  + `<path d='M0 0L0 ${EDGE} L64 0Z' fill='url(#g)'/><path d='M0 ${EDGE}' fill='none' stroke='#adc3da' stroke-width='.9'/>`,
  '0 0 64 18', "width='64' height='18'")

const drift = svg(
  "<path d='M0 22V15C14 9 26 7 40 10 54 4 76 3 92 9 104 6 118 6 128 11 144 3 170 2 186 9 200 5 222 6 240 15V22Z' fill='#fff' stroke='#bccee1' stroke-width='1' vector-effect='non-scaling-stroke'/>",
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

// Шапка Діда Мороза: червоний ковпак, що звисає вбік, хутряна облямівка й помпон.
// Намальована рівно — нахил і місце на куті задає CSS.
const hat = svg(
  "<defs><linearGradient id='r' x1='0' y1='0' x2='.8' y2='1'><stop offset='0' stop-color='#ef4b55'/><stop offset='.55' stop-color='#c91d2a'/><stop offset='1' stop-color='#8a0f18'/></linearGradient>"
  + "<radialGradient id='w' cx='.4' cy='.3' r='.8'><stop offset='.45' stop-color='#fff'/><stop offset='1' stop-color='#cfdbe8'/></radialGradient></defs>"
  + "<path d='M5 31C5.5 20 10.5 10 19.5 7 27 4.6 33.5 9 35.2 17.5L35.8 22.5C33.6 18.6 30.8 16.2 27.6 15.6 26.6 21 27.6 26.6 30.4 31Z' fill='url(#r)'/>"
  + "<path d='M27.6 15.6C30.8 16.2 33.6 18.6 35.8 22.5' fill='none' stroke='#6e0b13' stroke-opacity='.35' stroke-width='.9'/>"
  + "<path d='M11 27C12 19 15.5 13 21 10.5' fill='none' stroke='#fff' stroke-opacity='.22' stroke-width='1.6' stroke-linecap='round'/>"
  + "<rect x='2.5' y='27.5' width='31' height='8.5' rx='4.25' fill='url(#w)' stroke='#b7c7d8' stroke-width='.6'/>"
  + "<path d='M7 30.5h.01M12 33h.01M17.5 30.2h.01M23 32.8h.01M28.5 30.6h.01' stroke='#d6e1ec' stroke-width='1.6' stroke-linecap='round'/>"
  + "<circle cx='35.6' cy='24.2' r='3.9' fill='url(#w)' stroke='#b7c7d8' stroke-width='.6'/>",
  '0 0 40 40')

/** CSS-змінні для Snow.css. */
export const FESTIVE_ART = { '--snow-cap': cap, '--snow-drift': drift, '--snow-ball': ball, '--snow-hat': hat }
