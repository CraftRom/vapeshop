// «Інструкції»: розділи за роллю, ?topic= з інших сторінок, пошук,
// розшифровка артикула — та сама контрольна цифра, що на сервері.
import test from 'node:test'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
import {readFileSync,existsSync} from 'node:fs'
import {build} from 'esbuild'
import {JSDOM} from 'jsdom'

const root=fileURLToPath(new URL('../',import.meta.url))
const app=`
import React from 'react';import {createRoot} from 'react-dom/client';import {MemoryRouter,useLocation} from 'react-router-dom';
import Instructions from './src/pages/Instructions';import {setSession} from './src/api';
setSession({role:window.__ROLE,csrf_token:'x'})
function Where(){const l=useLocation();return <output data-where="1">{l.pathname+l.search}</output>}
createRoot(document.getElementById('root')).render(<MemoryRouter initialEntries={[window.__ENTRY]}><Instructions/><Where/></MemoryRouter>)`
const bundle=(await build({stdin:{contents:app,resolveDir:root,loader:'jsx'},bundle:true,write:false,format:'iife',jsx:'automatic',loader:{'.css':'empty'},define:{'import.meta.env.VITE_API_URL':'""','process.env.NODE_ENV':'"test"'}})).outputFiles[0].text
const {GUIDES,guidesFor,searchGuides}=await import('../src/guides.js')
const {checkDigit,decodeSku}=await import('../src/skuCode.js')

async function render(role,entry='/instructions'){
  const dom=new JSDOM('<div id="root"></div>',{url:'https://dashboard.example.test/',runScripts:'outside-only',pretendToBeVisual:true})
  dom.window.__ROLE=role;dom.window.__ENTRY=entry
  dom.window.requestAnimationFrame=(fn)=>setTimeout(fn,0)
  dom.window.eval(bundle)
  const until=Date.now()+3000
  while(!dom.window.document.querySelector('#guide-title')&&Date.now()<until)await new Promise(r=>setTimeout(r,10))
  return dom
}
async function waitFor(condition) {
  const until=Date.now()+4000
  while(!condition() && Date.now()<until) await new Promise(r=>setTimeout(r,15))
  assert.ok(condition(), 'navigation or search did not finish')
}
const topics=(dom)=>[...dom.window.document.querySelectorAll('.guide-nav-item')].map(n=>n.dataset.topic)
const title=(dom)=>dom.window.document.querySelector('#guide-title')?.textContent
function type(dom,input,value){
  const setter=Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype,'value').set
  setter.call(input,value);input.dispatchEvent(new dom.window.Event('input',{bubbles:true}))
}

test('every page help link points at an existing topic',()=>{
  const keys=new Set(GUIDES.map(g=>g.key))
  const pages=['Overview','Orders','Customers','Support','Catalog','Promos','Broadcasts','LandingPages','Blog','Documents','Settings','Operators','Bots','Backups','Logs']
  for(const name of pages){
    const code=readFileSync(new URL(`../src/pages/${name}.jsx`,import.meta.url),'utf8')
    const used=[...code.matchAll(/help="([\w-]+)"|HelpLink topic="([\w-]+)"/g)].map(m=>m[1]||m[2])
    assert.ok(used.length,`${name} links to its instruction`)
    for(const key of used)assert.ok(keys.has(key),`${name}: unknown topic ${key}`)
  }
})

test('screenshots referenced by the guide ship with the dashboard',()=>{
  for(const g of GUIDES)for(const b of g.blocks)if(b.shot){
    assert.match(b.shot.src,/^\/guide\/[\w-]+\.webp$/)
    assert.ok(existsSync(new URL(`../public${b.shot.src}`,import.meta.url)),b.shot.src)
    assert.ok(b.shot.alt.length>10,`${b.shot.src} needs a meaningful alt`)
  }
})

test('sections follow the role: manager, administrator, system administrator',()=>{
  const manager=guidesFor({admin:false,sysadmin:false}).map(g=>g.key)
  const admin=guidesFor({admin:true,sysadmin:false}).map(g=>g.key)
  const sys=guidesFor({admin:true,sysadmin:true}).map(g=>g.key)
  for(const k of ['operators','website','bots','backups','logs'])assert.ok(!manager.includes(k),k)
  assert.ok(admin.includes('operators')&&admin.includes('website')&&!admin.includes('backups'))
  assert.equal(sys.length,GUIDES.length)
  assert.ok(manager.includes('sku')&&manager.includes('support'))
})

test('the page opens the requested topic and falls back when the role cannot see it',async()=>{
  let dom=await render('operator','/instructions?topic=sku')
  try{
    assert.equal(title(dom),'Артикули (SKU)')
    assert.ok(!topics(dom).includes('backups'))
  }finally{dom.window.close()}
  dom=await render('operator','/instructions?topic=backups')
  try{assert.equal(title(dom),GUIDES[0].title)}finally{dom.window.close()}
  dom=await render('admin','/instructions?topic=backups')
  try{assert.equal(title(dom),'Резервні копії');assert.match(dom.window.document.body.textContent,/deploy\/restore\.sh/)}finally{dom.window.close()}
})

test('navigation updates the address, search finds word forms and jumps to the block',async()=>{
  const dom=await render('shop_admin')
  const doc=dom.window.document
  try{
    doc.querySelector('[data-topic="promos"]').click()
    await waitFor(()=>title(dom)==='Промокоди' && doc.querySelector('[data-where]').textContent==='/instructions?topic=promos')
    assert.equal(title(dom),'Промокоди')
    assert.equal(doc.querySelector('[data-where]').textContent,'/instructions?topic=promos')
    type(dom,doc.querySelector('input[aria-label="Пошук в інструкції"]'),'накладна')
    await waitFor(()=>[...doc.querySelectorAll('.guide-hit')].some(h=>h.textContent.includes('Накладна (ТТН)')))
    const hits=[...doc.querySelectorAll('.guide-hit')]
    assert.ok(hits.some(h=>h.textContent.includes('Накладна (ТТН)')),'«накладна» finds «Накладна (ТТН)»')
    hits.find(h=>h.textContent.includes('Накладна (ТТН)')).click()
    await waitFor(()=>title(dom)==='Замовлення' && doc.querySelector('[data-where]').textContent==='/instructions?topic=orders')
    assert.equal(title(dom),'Замовлення')
    assert.equal(doc.querySelector('[data-where]').textContent,'/instructions?topic=orders')
  }finally{dom.window.close()}
  assert.equal(searchGuides(guidesFor({admin:false,sysadmin:false}),'x').length,0)
})

test('SKU decoder matches the server check digit and explains a typo',async()=>{
  // backend/shop/services/sku.py: build(12, 4571) == "ELF-0012-004571-4"
  assert.equal(checkDigit('0012004571'),4)
  assert.deepEqual(decodeSku(' elf 0012 004571 4 ')?.canonical,'ELF-0012-004571-4')
  assert.equal(decodeSku('ELF-ELFB-G452A25H'),null)
  const dom=await render('operator','/instructions?topic=sku')
  const doc=dom.window.document
  try{
    const input=doc.querySelector('input[aria-label="Артикул для перевірки"]')
    assert.match(doc.querySelector('.sku-verdict').textContent,/коректний/)
    type(dom,input,'ELF-0012-004571-7')
    await waitFor(()=>doc.querySelector('.sku-verdict')?.textContent.includes('має бути 4'))
    assert.match(doc.querySelector('.sku-verdict').textContent,/має бути 4/)
    type(dom,input,'ELF-ELFB-G452A25H')
    await waitFor(()=>doc.querySelector('.sku-verdict')?.textContent.includes('не стандарт'))
    assert.match(doc.querySelector('.sku-verdict').textContent,/не стандарт/)
  }finally{dom.window.close()}
})
