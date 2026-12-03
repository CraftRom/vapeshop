// Швидкий перехід до нових замовлень і непрочитаних чатів у списку замовлень.
import test from 'node:test'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
import {build} from 'esbuild'
import {JSDOM} from 'jsdom'
const root=fileURLToPath(new URL('../',import.meta.url))
const bundle=(await build({stdin:{contents:`import React from 'react';import {createRoot} from 'react-dom/client';import {MemoryRouter,useLocation} from 'react-router-dom';import Orders from './src/pages/Orders';import {setSession} from './src/api';setSession({role:'operator',csrf_token:'a'.repeat(48)});function Page(){const location=useLocation();return <><output id="test-route">{location.pathname+location.search+location.hash}</output><Orders/></>};createRoot(document.getElementById('root')).render(<MemoryRouter initialEntries={['/orders']}><Page/></MemoryRouter>);`,resolveDir:root,loader:'jsx'},bundle:true,write:false,format:'iife',jsx:'automatic',loader:{'.css':'empty'},define:{'import.meta.env.VITE_API_URL':'""','process.env.NODE_ENV':'"test"'}})).outputFiles[0].text
const response=(data,status=200)=>new Response(JSON.stringify(data),{status,headers:{'content-type':'application/json'}})
const order=(id,status)=>({id,contact_surname:'Клієнт',contact_name:`Клієнт ${id}`,contact_patronymic:'',contact_phone:'+380671234567',status,payment_method:null,total:'100',items:[{name:'Товар',qty:1}],created_at:'2026-12-03T08:00:00Z',user:{id},attribution:{channel:'telegram_bot'}})
async function waitFor(check,label='DOM did not become ready'){const until=Date.now()+4500;while(Date.now()<until){if(check())return;await new Promise(r=>setTimeout(r,15))}assert.ok(check(),label)}

function mount({orders,unread}){
 const dom=new JSDOM('<!doctype html><html><body><div id="root"></div></body></html>',{url:'https://dashboard.example.test/orders',runScripts:'outside-only',pretendToBeVisual:true})
 const window=dom.window,scrolled=[]
 window.Headers=Headers;window.scrollTo=()=>{}
 window.HTMLElement.prototype.scrollIntoView=function(){scrolled.push(this.id)}
 window.fetch=async(input)=>{
  const url=new URL(input,window.location.href)
  if(url.pathname==='/api/orders')return response({items:orders,total:orders.length})
  if(url.pathname==='/api/orders/salesdrive-statuses')return response({statuses:[]})
  if(url.pathname==='/api/orders/unread/counts')return response(unread)
  return response({},404)
 }
 window.eval(bundle)
 const document=window.document
 return {window,document,scrolled,close:()=>window.close(),
  route:()=>document.getElementById('test-route').textContent,
  item:(kind)=>document.querySelector(`.orders-attention-item.${kind}`),
  key:(code,extra={},target=document.body)=>target.dispatchEvent(new window.KeyboardEvent('keydown',{code,bubbles:true,cancelable:true,...extra}))}
}
const nav=(item,label)=>[...item.querySelectorAll('button')].find(b=>(b.getAttribute('aria-label')||b.textContent).includes(label))

const page=[order(30,'new'),order(29,'shipped'),order(28,'new')]

test('unread chip is compact and names the count in its label',async()=>{
 const app=mount({orders:page,unread:{29:2,28:1}})
 try{
  await waitFor(()=>app.document.querySelectorAll('.order-unread').length===2)
  const chip=app.document.querySelector('#order-row-29 .order-unread')
  assert.equal(chip.querySelector('strong').textContent,'2')
  assert.match(chip.getAttribute('aria-label'),/2 непрочитаних/)
  assert.equal(chip.getAttribute('href'),'/orders/29#chat')
 }finally{app.close()}
})

test('buttons step through new orders and wrap around',async()=>{
 const app=mount({orders:page,unread:{}})
 try{
  await waitFor(()=>app.item('new-orders'))
  const item=app.item('new-orders')
  assert.match(item.textContent,/2 нові замовлення/)
  nav(item,'наступне').click()
  await waitFor(()=>item.textContent.includes('1 з 2'))
  assert.deepEqual(app.scrolled,['order-row-30'])
  assert.equal(app.document.activeElement.getAttribute('href'),'/orders/30')
  assert.ok(app.document.getElementById('order-row-30').classList.contains('is-jump-target'))
  nav(item,'наступне').click()
  await waitFor(()=>item.textContent.includes('2 з 2'))
  nav(item,'наступне').click()
  await waitFor(()=>item.textContent.includes('1 з 2'))
  nav(item,'попереднє').click()
  await waitFor(()=>item.textContent.includes('2 з 2'))
  assert.deepEqual(app.scrolled,['order-row-30','order-row-28','order-row-30','order-row-28'])
  button(item,'Відкрити').click()
  await waitFor(()=>app.route()==='/orders/28')
 }finally{app.close()}
})

test('M jumps between unread chats, Shift+M goes back, typing is ignored',async()=>{
 const app=mount({orders:page,unread:{29:2,28:1}})
 try{
  await waitFor(()=>app.item('unread-messages'))
  app.key('KeyM')
  await waitFor(()=>app.scrolled.length===1)
  assert.equal(app.scrolled[0],'order-row-29')
  app.key('KeyM')
  await waitFor(()=>app.scrolled.length===2)
  assert.equal(app.scrolled[1],'order-row-28')
  app.key('KeyM',{shiftKey:true})
  await waitFor(()=>app.scrolled.length===3)
  assert.equal(app.scrolled[2],'order-row-29')
  const search=app.document.querySelector('input[type="search"]')
  app.key('KeyM',{},search)
  app.key('KeyN',{ctrlKey:true})
  await new Promise(r=>setTimeout(r,60))
  assert.equal(app.scrolled.length,3,'typing in search or shortcuts with modifiers do not jump')
  button(app.item('unread-messages'),'Відкрити чат').click()
  await waitFor(()=>app.route()==='/orders/29#chat')
 }finally{app.close()}
})

test('unread chat outside the current page opens directly',async()=>{
 const app=mount({orders:page,unread:{5:3,7:1}})
 try{
  await waitFor(()=>app.item('unread-messages'))
  const item=app.item('unread-messages')
  assert.match(item.textContent,/4 непрочитані повідомлення/)
  assert.match(item.textContent,/поза цією сторінкою/)
  button(item,'Чат №7').click()
  await waitFor(()=>app.route()==='/orders/7#chat')
 }finally{app.close()}
})

function button(scope,label){return [...scope.querySelectorAll('button')].find(b=>b.textContent.replace(/\s+/g,' ').trim().startsWith(label))}
