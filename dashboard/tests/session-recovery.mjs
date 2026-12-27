import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import test from 'node:test'

function harness() {
  const source = readFileSync('src/api.js', 'utf8')
  const transport = source.slice(source.indexOf('const TOKEN_KEY'), source.indexOf('async function uploadChatPdf'))
  const window = { location: { origin: 'https://shop.example', href: '/' } }
  const storage = { setItem() {}, removeItem() {} }
  const pending = []
  const fetch = () => new Promise(resolve => pending.push(resolve))
  const api = new Function('window', 'sessionStorage', 'localStorage', 'fetch', `
    const BASE = '/api'
    const clearChatDrafts = () => {}, suspendChatDrafts = () => {}, activateChatDrafts = () => {}
    ${transport.replaceAll('export ', '')}
    return { getToken, restoreSession, setSession, clearToken, authorizedFetch, consumeOrderEvents }
  `)(window, storage, storage, fetch)
  return { api, window, pending }
}

test('duplicate session probes share one request and a late 401 cannot undo login', async () => {
  const { api, pending } = harness()
  const probes = [api.restoreSession(), api.restoreSession()]
  assert.equal(pending.length, 1)
  api.setSession({ name: 'current' })
  pending.shift()({ status: 401 })
  assert.deepEqual(await Promise.all(probes), [true, true])
  assert.equal(api.getToken(), true)
})

test('logout wins over a late successful session response', async () => {
  const { api, pending } = harness()
  const result = api.restoreSession()
  api.clearToken()
  pending.shift()({ status: 200, ok: true, json: async () => ({ name: 'old' }) })
  assert.equal(await result, false)
  assert.equal(api.getToken(), false)
})

test('only a 401 for the active session redirects to login', async () => {
  const { api, window, pending } = harness()
  api.setSession({})
  const requests = [api.authorizedFetch('/orders'), api.consumeOrderEvents(() => {})]
  api.setSession({})
  for (const request of requests) {
    pending.shift()({ status: 401 })
    await assert.rejects(request, { status: 401 })
    assert.equal(api.getToken(), true)
    assert.equal(window.location.href, '/')
  }
  const current = api.authorizedFetch('/orders')
  pending.shift()({ status: 401 })
  await assert.rejects(current, { status: 401 })
  assert.equal(api.getToken(), false)
  assert.equal(window.location.href, '/login')
})
