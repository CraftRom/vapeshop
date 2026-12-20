import test from 'node:test'
import assert from 'node:assert/strict'
import { mount, waitFor } from './helpers.mjs'

const logs = (app) => app.calls.filter((c) => c.url.pathname === '/api/public/client-log' && c.method === 'POST')

test('JS errors from our own scripts go to the storefront log once, without query strings', async () => {
  const app = mount({ path: '/catalog?phone=0671234567' })
  try {
    await waitFor(() => app.document.querySelector('h1'))
    const fire = (filename, message = 'boom') => app.window.dispatchEvent(new app.window.ErrorEvent('error', { message, filename, lineno: 3, colno: 7, error: new app.window.TypeError(message) }))
    fire('https://vapora.example/assets/index-1.js')
    fire('https://vapora.example/assets/index-1.js')  // той самий — не дублюємо
    fire('chrome-extension://abc/inject.js', 'extension noise')
    fire('', 'Script error.')
    await waitFor(() => logs(app).length === 1, 'one report')
    await new Promise((resolve) => setTimeout(resolve, 50))
    assert.equal(logs(app).length, 1)
    const body = logs(app)[0].body
    assert.equal(body.event, 'site.runtime.error')
    assert.equal(body.level, 'error')
    assert.equal(body.message, 'boom')
    assert.equal(body.error_name, 'TypeError')
    assert.equal(body.path, '/catalog')
    assert.deepEqual(body.details, { file: '/assets/index-1.js', line: 3, column: 7 })
    assert.ok(!JSON.stringify(body).includes('0671234567'), 'no query string in the report')
  } finally { app.close() }
})

test('unhandled promise rejections are reported, aborted requests are not', async () => {
  const app = mount()
  try {
    await waitFor(() => app.document.querySelector('h1'))
    const reject = (reason) => {
      const event = new app.window.Event('unhandledrejection')
      event.reason = reason
      app.window.dispatchEvent(event)
    }
    reject(new app.window.DOMException('aborted', 'AbortError'))
    reject(new Error('quote failed'))
    await waitFor(() => logs(app).length === 1)
    assert.equal(logs(app)[0].body.event, 'site.runtime.unhandled_rejection')
    assert.equal(logs(app)[0].body.message, 'quote failed')
  } finally { app.close() }
})
