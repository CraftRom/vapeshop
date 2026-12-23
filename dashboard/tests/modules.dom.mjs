// Етап 5: «Потребує дії» на огляді, час очікування в підтримці, CSV-експорт і групові дії з клієнтами.
import test from 'node:test'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
import {build} from 'esbuild'
import {JSDOM} from 'jsdom'
import {waitingLabel} from '../src/waiting.js'

const root=fileURLToPath(new URL('../',import.meta.url))
const bundle=(await build({stdin:{contents:`import React from 'react';import {createRoot} from 'react-dom/client';import {MemoryRouter,useLocation} from 'react-router-dom';import Customers from './src/pages/Customers';import Orders from './src/pages/Orders';import CommerceWorkspace from './src/components/CommerceWorkspace';import {ToastProvider} from './src/components/ui';import {setSession} from './src/api';
setSession({role:window.__role||'admin',csrf_token:'x'})
function Where(){const l=useLocation();return <output id="where">{l.pathname}{l.search}</output>}
const Page={orders:Orders,customers:Customers,overview:CommerceWorkspace}[window.__page]
createRoot(document.getElementById('root')).render(<ToastProvider><MemoryRouter initialEntries={[window.__start||'/']}><Page/><Where/></MemoryRouter></ToastProvider>);`,resolveDir:root,loader:'jsx'},bundle:true,write:false,format:'iife',jsx:'automatic',loader:{'.css':'empty'},define:{'import.meta.env.VITE_API_URL':'""','process.env.NODE_ENV':'"test"'}})).outputFiles[0].text
async function waitFor(check){const until=Date.now()+8000;while(Date.now()<until){if(check())return;await new Promise(r=>setTimeout(r,15))}assert.ok(check(),String(check))}
const response=(value,status=200,headers={})=>new Response(typeof value==='string'?value:JSON.stringify(value),{status,headers:{'content-type':'application/json',...headers}})

const customers=[
 {id:1,tg_id:11,first_name:'Іра',referral_code:'A1',orders_count:3,total_spent:'900',bonus_balance:'0',created_at:'2026-12-01T10:00:00Z'},
 {id:2,tg_id:12,first_name:'Олег',referral_code:'A2',orders_count:0,total_spent:'0',bonus_balance:'0',created_at:'2026-12-02T10:00:00Z'},
]
const operations=(attention)=>({generated_at:'2026-12-23T10:00:00Z',orders:{new:2,open:3,without_tracking:0},channels:{miniapp:1,bot:1,unknown:1},
 stock:{available:10,low:0,out:1,unpriced:0,missing_photos:0},low_stock_threshold:3,queue:[],products:[],attention})

function mount(page,start,role='admin'){
 const dom=new JSDOM('<div id="root"></div>',{url:'https://dashboard.example.test/',runScripts:'outside-only',pretendToBeVisual:true})
 const calls=[],downloads=[]
 const w=dom.window
 w.Headers=Headers;w.scrollTo=()=>{};w.__page=page;w.__start=start;w.__role=role;w.confirm=()=>true
 w.URL.createObjectURL=()=>'blob:x';w.URL.revokeObjectURL=()=>{}
 w.HTMLAnchorElement.prototype.click=function(){downloads.push(this.download)}
 w.fetch=async(input,init={})=>{
  const url=new URL(input,'https://dashboard.example.test');calls.push({url,init})
  if(url.pathname==='/api/customers')return response({items:customers,total:2,limit:50,offset:0,has_more:false,segments:{}})
  if(url.pathname==='/api/customers/bulk')return response({changed:JSON.parse(init.body).ids.slice(0,1),skipped:JSON.parse(init.body).ids.slice(1)})
  if(url.pathname.endsWith('/export.csv'))return response('\ufeffID;Ім\'я\r\n',200,{'content-type':'text/csv','content-disposition':'attachment; filename="customers_2026-12-23_1200.csv"'})
  if(url.pathname==='/api/orders')return response({items:[],total:0,limit:50,offset:0,has_more:false})
  if(url.pathname==='/api/orders/operations')return response(operations(w.__attention))
  return response({})
 }
 return {dom,calls,downloads,doc:w.document,run:()=>w.eval(bundle)}
}

test('waiting label: minutes, hours, days and urgency',()=>{
 const now=Date.parse('2026-12-23T12:00:00Z')
 const ago=minutes=>new Date(now-minutes*60000).toISOString()
 assert.equal(waitingLabel(null,now),null)
 assert.deepEqual(waitingLabel(ago(0.5),now),{text:'Чекає щойно',level:'fresh'})
 assert.deepEqual(waitingLabel(ago(25),now),{text:'Чекає 25 хв',level:'fresh'})
 assert.deepEqual(waitingLabel(ago(95),now),{text:'Чекає 1 год 35 хв',level:'slow'})
 assert.deepEqual(waitingLabel(ago(300),now),{text:'Чекає 5 год',level:'late'})
 assert.deepEqual(waitingLabel(ago(3*1440+5),now),{text:'Чекає 3 д',level:'late'})
})

test('overview «Потребує дії» lists only non-zero items, most urgent first',async t=>{
 const view=mount('overview','/')
 t.after(()=>view.dom.window.close())
 view.dom.window.__attention={support_awaiting:3,support_oldest:new Date(Date.now()-5*3600000).toISOString(),reviews_pending:1}
 view.run()
 await waitFor(()=>view.doc.querySelectorAll('.commerce-attention li').length>0)
 const items=[...view.doc.querySelectorAll('.commerce-attention li')]
 assert.deepEqual(items.map(li=>li.querySelector('a').getAttribute('href')),['/support?sort=waiting','/orders?queue=new','/reviews','/catalog?inventory=out'])
 assert.match(items[0].textContent,/^3Клієнти чекають відповідіНайдовше: 5 год/)
 assert.equal(items[0].className,'late')
})

test('overview says when nothing needs attention',async t=>{
 const view=mount('overview','/')
 t.after(()=>view.dom.window.close())
 view.dom.window.__attention={support_awaiting:0,support_oldest:null,reviews_pending:0}
 view.run()
 await waitFor(()=>view.doc.querySelector('.commerce-attention'))
 // Нові замовлення й «немає в наявності» з operations() все ще є — тож список не порожній.
 assert.equal(view.doc.querySelectorAll('.commerce-attention li').length,2)
})

test('customers export sends the current search, segment and sort; uses the server file name',async t=>{
 const view=mount('customers','/customers?segment=repeat&sort=spent-desc&search=%D0%86%D1%80%D0%B0')
 t.after(()=>view.dom.window.close())
 view.run()
 const button=()=>[...view.doc.querySelectorAll('button')].find(b=>b.textContent==='Експорт CSV')
 await waitFor(()=>button())
 button().click()
 await waitFor(()=>view.downloads.length===1)
 const call=view.calls.find(c=>c.url.pathname==='/api/customers/export.csv')
 assert.deepEqual(Object.fromEntries(call.url.searchParams),{search:'Іра',sort:'spent-desc',segment:'repeat'})
 assert.equal(view.downloads[0],'customers_2026-12-23_1200.csv')
})

test('managers do not see export or bulk bonus',async t=>{
 const view=mount('customers','/customers','operator')
 t.after(()=>view.dom.window.close())
 view.run()
 await waitFor(()=>view.doc.querySelectorAll('tbody tr').length===2)
 assert.ok(![...view.doc.querySelectorAll('button')].some(b=>b.textContent==='Експорт CSV'))
 view.doc.querySelector('tbody input[type=checkbox]').click()
 await waitFor(()=>view.doc.querySelector('.customer-bulk'))
 assert.equal(view.doc.querySelector('.customer-bulk-bonus'),null)
})

test('bulk block: select all, confirm, one request, selection cleared',async t=>{
 const view=mount('customers','/customers')
 t.after(()=>view.dom.window.close())
 view.run()
 await waitFor(()=>view.doc.querySelectorAll('tbody tr').length===2)
 view.doc.querySelector('thead input[type=checkbox]').click()
 await waitFor(()=>view.doc.querySelector('.customer-bulk')?.textContent.includes('Вибрано 2 з 2'))
 assert.equal(view.doc.querySelectorAll('tr.is-selected').length,2)
 ;[...view.doc.querySelectorAll('.customer-bulk button')].find(b=>b.textContent==='Заблокувати').click()
 await waitFor(()=>view.calls.some(c=>c.url.pathname==='/api/customers/bulk'))
 const body=JSON.parse(view.calls.find(c=>c.url.pathname==='/api/customers/bulk').init.body)
 assert.deepEqual(body,{ids:[1,2],action:'block'})
 await waitFor(()=>view.doc.body.textContent.includes('Заблоковано: 1 · без змін: 1'))
 await waitFor(()=>!view.doc.querySelector('.customer-bulk'))
})

test('bulk bonus asks for a positive amount and sends it',async t=>{
 const view=mount('customers','/customers')
 t.after(()=>view.dom.window.close())
 view.run()
 await waitFor(()=>view.doc.querySelectorAll('tbody tr').length===2)
 view.doc.querySelectorAll('tbody input[type=checkbox]')[1].click()
 await waitFor(()=>view.doc.querySelector('.customer-bulk-bonus input'))
 const input=view.doc.querySelector('.customer-bulk-bonus input')
 const setter=Object.getOwnPropertyDescriptor(view.dom.window.HTMLInputElement.prototype,'value').set
 setter.call(input,'25,5');input.dispatchEvent(new view.dom.window.Event('input',{bubbles:true}))
 const go=()=>[...view.doc.querySelectorAll('.customer-bulk button')].find(b=>b.textContent==='Нарахувати')
 await waitFor(()=>!go().disabled)
 go().click()
 await waitFor(()=>view.calls.some(c=>c.url.pathname==='/api/customers/bulk'))
 assert.deepEqual(JSON.parse(view.calls.find(c=>c.url.pathname==='/api/customers/bulk').init.body),{ids:[2],action:'bonus',bonus_delta:25.5,bonus_reason:'manual'})
})

test('orders export follows the list filters',async t=>{
 const view=mount('orders','/orders?queue=new&sort=total-desc')
 t.after(()=>view.dom.window.close())
 view.run()
 const button=()=>[...view.doc.querySelectorAll('button')].find(b=>b.textContent==='Експорт CSV')
 await waitFor(()=>button())
 button().click()
 await waitFor(()=>view.calls.some(c=>c.url.pathname==='/api/orders/export.csv'))
 const params=Object.fromEntries(view.calls.find(c=>c.url.pathname==='/api/orders/export.csv').url.searchParams)
 assert.equal(params.queue,'new');assert.equal(params.sort,'total-desc')
 assert.equal(params.limit,undefined);assert.equal(params.paginated,undefined)
})
