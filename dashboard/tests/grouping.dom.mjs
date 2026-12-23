// Етап 4: групування всередині сторінок — дні в замовленнях, сегменти клієнтів.
import test from 'node:test'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
import {build} from 'esbuild'
import {JSDOM} from 'jsdom'
import {groupConsecutive,groupByDay,dayLabel,localDay,plural} from '../src/grouping.js'

const root=fileURLToPath(new URL('../',import.meta.url))
const bundle=(await build({stdin:{contents:`import React from 'react';import {createRoot} from 'react-dom/client';import {MemoryRouter,useLocation} from 'react-router-dom';import Customers from './src/pages/Customers';import Orders from './src/pages/Orders';import {ToastProvider} from './src/components/ui';import {setSession} from './src/api';
setSession({role:'admin',csrf_token:'x'})
function Where(){const l=useLocation();return <output id="where">{l.search}</output>}
const Page=window.__page==='orders'?Orders:Customers
createRoot(document.getElementById('root')).render(<ToastProvider><MemoryRouter initialEntries={[window.__start||'/']}><Page/><Where/></MemoryRouter></ToastProvider>);`,resolveDir:root,loader:'jsx'},bundle:true,write:false,format:'iife',jsx:'automatic',loader:{'.css':'empty'},define:{'import.meta.env.VITE_API_URL':'""','process.env.NODE_ENV':'"test"'}})).outputFiles[0].text
async function waitFor(check){const until=Date.now()+8000;while(Date.now()<until){if(check())return;await new Promise(r=>setTimeout(r,15))}assert.ok(check(),String(check))}
const response=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{'content-type':'application/json'}})

const now=new Date()
const at=(daysAgo,hour)=>new Date(now.getFullYear(),now.getMonth(),now.getDate()-daysAgo,hour).toISOString()
const order=(id,daysAgo,total)=>({id,contact_name:'Покупець',contact_phone:'+380671234567',status:'new',payment_method:'cod',total:String(total),items:[],created_at:at(daysAgo,10),user:{id:1},attribution:{source:'telegram_bot'}})
const orders=[order(5,0,100),order(4,0,250),order(3,1,80),order(2,9,40)]
const customers=[{id:1,tg_id:11,referral_code:'A1',orders_count:3,total_spent:'900',bonus_balance:'0',created_at:'2026-12-01T10:00:00Z'}]
const segments={buyers:12,repeat:4,no_orders:30,telegram:35,website:7,blocked:1}

function mount(page,start){
 const dom=new JSDOM('<div id="root"></div>',{url:'https://dashboard.example.test/',runScripts:'outside-only',pretendToBeVisual:true})
 const calls=[]
 dom.window.Headers=Headers;dom.window.scrollTo=()=>{};dom.window.__page=page;dom.window.__start=start;dom.window.confirm=()=>true
 dom.window.fetch=async(input)=>{
  const url=new URL(input,'https://dashboard.example.test');calls.push(url)
  if(url.pathname==='/api/customers'){
   const segment=url.searchParams.get('segment')
   const items=segment==='blocked'?[]:customers
   return response({items,total:items.length,limit:50,offset:0,has_more:false,segments})
  }
  if(url.pathname==='/api/orders'){
   const sorted=url.searchParams.get('sort')==='total-desc'?[...orders].sort((a,b)=>b.total-a.total):orders
   return response({items:sorted,total:sorted.length,limit:50,offset:0,has_more:false})
  }
  if(url.pathname==='/api/orders/salesdrive-statuses')return response({statuses:[]})
  if(url.pathname.startsWith('/api/orders/unread'))return response({})
  return response({})
 }
 dom.window.eval(bundle)
 return {dom,calls,doc:dom.window.document}
}

test('consecutive groups keep server order and split only on change',()=>{
 const rows=[{c:'А'},{c:'А'},{c:'Б'},{c:'А'}]
 assert.deepEqual(groupConsecutive(rows,r=>r.c).map(g=>[g.key,g.items.length]),[['А',2],['Б',1],['А',1]])
 assert.deepEqual(groupConsecutive([],r=>r.c),[])
})

test('day labels: today, yesterday, weekday this year, year for older dates',()=>{
 const base=new Date(2026,11,23,15)
 assert.equal(dayLabel('2026-12-23',base),'Сьогодні')
 assert.equal(dayLabel('2026-12-22',base),'Вчора')
 assert.equal(dayLabel('2026-12-21',base),'Понеділок, 21 грудня')
 assert.equal(dayLabel('2025-12-31',base),'31 грудня 2025')
 assert.equal(dayLabel('',base),'Без дати')
 assert.equal(localDay('not a date'),'')
 const groups=groupByDay([{created_at:new Date(2026,11,23,9).toISOString()},{created_at:new Date(2026,11,23,1).toISOString()},{created_at:new Date(2026,11,22,23).toISOString()}],base)
 assert.deepEqual(groups.map(g=>[g.label,g.items.length]),[['Сьогодні',2],['Вчора',1]])
})

test('Ukrainian plural forms',()=>{
 const forms=['замовлення','замовлення','замовлень']
 assert.deepEqual([1,2,4,5,11,12,14,21,22,25,101,111].map(n=>plural(n,['товар','товари','товарів'])),
  ['товар','товари','товари','товарів','товарів','товарів','товарів','товар','товари','товарів','товар','товарів'])
 assert.equal(plural(3,forms),'замовлення')
})

test('orders sorted by date show day headers with count and sum; by sum the list is flat',async t=>{
 const {dom,doc}=mount('orders','/orders')
 t.after(()=>dom.window.close())
 await waitFor(()=>doc.querySelectorAll('.orders-day-head').length===3)
 const heads=[...doc.querySelectorAll('.orders-day-head')].map(h=>[...h.children].map(c=>c.textContent.trim()).join(' | '))
 assert.match(heads[0],/^Сьогодні \| 2 замовлення · 350/)
 assert.equal(heads[1],'Вчора | 1 замовлення')
 assert.equal(doc.querySelectorAll('.orders-day')[0].getAttribute('role'),'group')
 // Перемикання на «Сума: більші» — дні перемішані, заголовків немає.
 const select=doc.querySelector('.filter-sort select')
 select.value='total-desc';select.dispatchEvent(new dom.window.Event('change',{bubbles:true}))
 await waitFor(()=>doc.getElementById('where').textContent.includes('sort=total-desc'))
 await waitFor(()=>doc.querySelectorAll('.orders-day-head').length===0&&doc.querySelectorAll('.order-row, article').length>0)
})

test('customer segments filter on the server, show counts and live in the address',async t=>{
 const {dom,calls,doc}=mount('customers','/customers')
 t.after(()=>dom.window.close())
 const button=label=>[...doc.querySelectorAll('.customer-segments button')].find(b=>b.textContent.startsWith(label))
 await waitFor(()=>button('Постійні')?.textContent.includes('4'))
 assert.equal(button('Усі').getAttribute('aria-pressed'),'true')
 button('Постійні').click()
 await waitFor(()=>calls.some(u=>u.pathname==='/api/customers'&&u.searchParams.get('segment')==='repeat'))
 await waitFor(()=>button('Постійні').getAttribute('aria-pressed')==='true')
 assert.equal(doc.getElementById('where').textContent,'?segment=repeat')
 // Порожній сегмент — окреме пояснення й шлях назад.
 button('Заблоковані').click()
 await waitFor(()=>doc.body.textContent.includes('У цьому сегменті поки нікого'))
 assert.ok(button('Заблоковані').textContent.includes('1'),'лічильники не зникають під час перемикання')
 ;[...doc.querySelectorAll('button')].find(b=>b.textContent==='Показати всіх клієнтів').click()
 await waitFor(()=>button('Усі').getAttribute('aria-pressed')==='true')
})

test('unknown segment from an old link is ignored',async t=>{
 const {dom,calls}=mount('customers','/customers?segment=vip')
 t.after(()=>dom.window.close())
 await waitFor(()=>calls.some(u=>u.pathname==='/api/customers'))
 assert.equal(calls.find(u=>u.pathname==='/api/customers').searchParams.get('segment'),null)
})
