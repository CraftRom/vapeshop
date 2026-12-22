// Картка «Здоров'я вітрини» на Огляді: стан, проблеми з підказкою, помилка API.
import test from 'node:test'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
import {build} from 'esbuild'
import {JSDOM} from 'jsdom'

const root=fileURLToPath(new URL('../',import.meta.url))
const built=await build({stdin:{contents:`import React from 'react';import {createRoot} from 'react-dom/client';import Health from './src/components/StorefrontHealth';import {setSession} from './src/api';setSession({role:'admin',csrf_token:'a'.repeat(48)});createRoot(document.getElementById('root')).render(<Health/>);`,resolveDir:root,loader:'jsx'},bundle:true,write:false,format:'iife',jsx:'automatic',loader:{'.css':'empty'},define:{'import.meta.env.VITE_API_URL':'""','process.env.NODE_ENV':'"test"'}})
const bundle=built.outputFiles[0].text
const response=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{'content-type':'application/json'}})
const report={status:'fail',generated_at:'2026-12-22T12:00:00Z',checks:[
  {key:'catalog',title:'Каталог сайту',status:'ok',value:'40 товарів',hint:''},
  {key:'checkout_site',title:'Оформлення: Сайт',status:'fail',value:'кошик 15 → оформлення 0 → замовлення 0 (2 дні)',hint:'Перевірте кнопку й кошик.'},
  {key:'js_miniapp',title:'Помилки JS: Mini App',status:'warn',value:'25 за годину',hint:'Панель → Журнали'},
]}
async function waitFor(check){const until=Date.now()+4500;while(Date.now()<until){if(check())return;await new Promise(r=>setTimeout(r,15))}assert.ok(check(),'DOM did not become ready')}
function mount(answer){
  const dom=new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>',{url:'https://dashboard.example.test/',runScripts:'outside-only',pretendToBeVisual:true})
  const window=dom.window,calls=[]
  window.Headers=Headers
  window.fetch=async(input)=>{const url=new URL(input,window.location.href);calls.push(url.pathname);return url.pathname==='/api/storefront/health'?answer():response({},404)}
  window.eval(bundle)
  return {document:window.document,calls,close:()=>window.close()}
}

test('shows overall state and every check with its hint',async()=>{
  const app=mount(()=>response(report))
  try{
    await waitFor(()=>app.document.querySelectorAll('.storefront-health-list li').length===3)
    assert.equal(app.calls[0],'/api/storefront/health')
    assert.match(app.document.querySelector('h3 .chip.bad').textContent,/Проблема/)
    const failed=app.document.querySelector('li.health-fail')
    assert.match(failed.textContent,/Оформлення: Сайт/)
    assert.match(failed.textContent,/Перевірте кнопку й кошик/)
    assert.ok(app.document.querySelector('li.health-warn .chip.warn'))
    assert.doesNotMatch(app.document.querySelector('li.health-ok').textContent,/Перевірте/)
  }finally{app.close()}
})

test('all ok says so; API failure shows an error, not a fake state',async()=>{
  const ok=mount(()=>response({...report,status:'ok',checks:[report.checks[0]]}))
  try{await waitFor(()=>/Усе в нормі/.test(ok.document.body.textContent));assert.match(ok.document.querySelector('h3 .chip.ok').textContent,/У нормі/)}finally{ok.close()}
  const broken=mount(()=>response({detail:'Тимчасова помилка'},503))
  try{
    await waitFor(()=>/Тимчасова помилка/.test(broken.document.body.textContent))
    assert.equal(broken.document.querySelectorAll('.storefront-health-list li').length,0)
    assert.doesNotMatch(broken.document.body.textContent,/Усе в нормі/)
  }finally{broken.close()}
})
