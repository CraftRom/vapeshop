import test from 'node:test'
import assert from 'node:assert/strict'
import { config, mount, response, waitFor } from './helpers.mjs'

const festive = (value) => (url) => url.pathname === '/api/public/site-config' ? response({ ...config, festive: value }) : null

test('festive season shows decorative snow that screen readers skip', async () => {
  const app = mount({ routes: festive(true) })
  try {
    await waitFor(() => app.document.querySelector('.snow') && app.document.documentElement.classList.contains('festive'), 'snow did not appear')
    const snow = app.document.querySelector('.snow')
    assert.equal(snow.getAttribute('aria-hidden'), 'true')
    assert.ok(snow.querySelectorAll('i').length >= 18)
    assert.match(snow.querySelector('i').getAttribute('style'), /--duration: [\d.]+s/)
    assert.ok(app.document.documentElement.classList.contains('festive'), 'шапки снігу й кульки на кнопках')
    // Малюнки (сніг на кнопках, кулька) приходять CSS-змінними лише в сезон.
    for (const name of ['--snow-cap', '--snow-ball', '--snow-drift']) {
      assert.match(app.document.documentElement.style.getPropertyValue(name), /^url\("data:image\/svg\+xml,/, name)
    }
  } finally { app.close() }
})

test('no snow outside the season', async () => {
  const app = mount({ routes: festive(false) })
  try {
    await waitFor(() => app.document.querySelector('article.product'))
    assert.equal(app.document.querySelector('.snow'), null)
    assert.ok(!app.document.documentElement.classList.contains('festive'))
    assert.equal(app.document.documentElement.style.getPropertyValue('--snow-cap'), '')
  } finally { app.close() }
})

test('visitors who asked for less motion get no falling snow, only the static decorations', async () => {
  const setup = (window) => {
    window.matchMedia = (query) => ({ matches: query.includes('reduce'), media: query, addEventListener() {}, removeEventListener() {} })
  }
  const app = mount({ routes: festive(true), setup })
  try {
    await waitFor(() => app.document.querySelector('article.product') && app.document.documentElement.classList.contains('festive'))
    assert.equal(app.document.querySelector('.snow'), null)
  } finally { app.close() }
})

test('hovering a button lets fine snow fall from under its snow cap, each flake fading from its own 40–60 % line', async () => {
  const app = mount({ routes: festive(true) })
  try {
    await waitFor(() => app.document.querySelector('.snow') && app.document.querySelector('.btn'))
    const button = app.document.querySelector('.btn')
    button.getBoundingClientRect = () => ({ left: 10, top: 20, width: 200, height: 44, right: 210, bottom: 64 })
    // Слухач ставиться в ефекті після першого малювання — наводимо, доки шар не зʼявиться.
    await waitFor(() => {
      button.dispatchEvent(new app.window.MouseEvent('pointerover', { bubbles: true }))
      return app.document.querySelector('.btn-flurry')
    }, 'flurry did not appear')
    const flurry = app.document.querySelector('.btn-flurry')
    assert.equal(flurry.getAttribute('aria-hidden'), 'true')
    const lanes = [...flurry.querySelectorAll('span')]
    assert.ok(lanes.length >= 4 && lanes.length <= 16, 'сніжок рідкий')
    for (const lane of lanes) {
      const fade = Number(lane.getAttribute('style').match(/--fade: (\d+)%/)[1])
      assert.ok(fade >= 40 && fade <= 60, `fade ${fade}`)
    }
    button.dispatchEvent(new app.window.MouseEvent('pointerout', { bubbles: true, relatedTarget: app.document.body }))
    await waitFor(() => !app.document.querySelector('.btn-flurry'), 'flurry did not stop')
  } finally { app.close() }
})

test('falling snow stays in the top of the screen: full to 40 %, melting by 60 %, none below', async () => {
  const { readFileSync, readdirSync } = await import('node:fs')
  const assets = new URL('../dist/assets/', import.meta.url)
  const css = readdirSync(assets).filter((n) => n.endsWith('.css')).map((n) => readFileSync(new URL(n, assets), 'utf8')).join('')
  assert.match(css, /\.snow\{[^}]*height:60vh/)
  assert.match(css, /\.snow\{[^}]*mask-image:linear-gradient\((to bottom,)?#000 66\.6%,(transparent|#0000)( 100%)?\)/)
  // Падіння — через Web Animations API (Snow.jsx, useFalling) на всю висоту шару, а не CSS
  // @keyframes зі змінними: такі Chrome перераховує в основному потоці кожного кадру.
  assert.doesNotMatch(css, /@keyframes snow-(fall|sway)/)
  const { readFileSync: read } = await import('node:fs')
  const jsx = read(new URL('../src/Snow.jsx', import.meta.url), 'utf8')
  assert.match(jsx, /translate3d\(\$\{f\['--drift'\]\}, calc\(60vh \+ 24px\), 0\)/)
  // Розмір сніжинки — від розміру екрана, а не фіксовані пікселі.
  assert.match(css, /--flake:clamp\(/)
})

test('visitors can stop the falling snow from the footer, and the choice is remembered', async () => {
  const app = mount({ routes: festive(true) })
  try {
    await waitFor(() => app.document.querySelector('.snow'), 'snow did not appear')
    const toggle = () => [...app.document.querySelectorAll('footer button')].find((b) => /сніг/.test(b.textContent))
    await waitFor(() => toggle(), 'no snow switch in the footer')
    assert.equal(toggle().textContent, 'Вимкнути сніг')
    toggle().click()
    await waitFor(() => !app.document.querySelector('.snow'), 'snow kept falling')
    assert.ok(app.document.documentElement.classList.contains('snow-off'))
    assert.ok(app.document.documentElement.classList.contains('festive'), 'static snow caps stay')
    assert.equal(app.window.localStorage.getItem('vapora.snow'), 'off')
    assert.equal(toggle().textContent, 'Увімкнути сніг')
    toggle().click()
    await waitFor(() => app.document.querySelector('.snow'), 'snow did not come back')
    assert.equal(app.window.localStorage.getItem('vapora.snow'), null)
  } finally { app.close() }
})
