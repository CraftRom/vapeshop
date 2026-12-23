// Етап 3: сортування списків панелі — логіка, заголовки з aria-sort, адреса сторінки й запит на сервер.
import test from 'node:test'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
import {build} from 'esbuild'
import {JSDOM} from 'jsdom'
import {parseSort,nextSort,ariaSort,sortRows,time} from '../src/sorting.js'

const root=fileURLToPath(new URL('../',import.meta.url))
const bundle=(await build({stdin:{contents:`import React from 'react';import {createRoot} from 'react-dom/client';import {MemoryRouter,useLocation} from 'react-router-dom';import Customers from './src/pages/Customers';import Operators from './src/pages/Operators';import {ToastProvider} from './src/components/ui';import {setSession} from './src/api';
setSession({role:'admin',csrf_token:'x'})
function Where(){const l=useLocation();return <output id="where">{l.search}</output>}
const Page=window.__page==='operators'?Operators:Customers
createRoot(document.getElementById('root')).render(<ToastProvider><MemoryRouter initialEntries={[window.__start||'/']}><Page/><Where/></MemoryRouter></ToastProvider>);`,resolveDir:root,loader:'jsx'},bundle:true,write:false,format:'iife',jsx:'automatic',loader:{'.css':'empty'},define:{'import.meta.env.VITE_API_URL':'""','process.env.NODE_ENV':'"test"'}})).outputFiles[0].text
async function waitFor(check){const until=Date.now()+8000;while(Date.now()<until){if(check())return;await new Promise(r=>setTimeout(r,15))}assert.ok(check(),String(check))}
const response=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{'content-type':'application/json'}})
const customers=[{id:1,tg_id:11,referral_code:'A1',orders_count:3,total_spent:'900',bonus_balance:'0',created_at:'2026-12-01T10:00:00Z'},{id:2,tg_id:12,referral_code:'B2',orders_count:1,total_spent:'100',bonus_balance:'0',created_at:'2026-12-10T10:00:00Z'}]
const operators=[{id:1,login:'yana',name:'Яна',role:'operator',role_title:'Менеджер',is_active:true,last_login_at:'2026-12-20T10:00:00Z'},{id:2,login:'andrii',name:'Андрій',role:'shop_admin',role_title:'Адміністратор',is_active:true,last_login_at:null},{id:3,login:'bohdan',name:'Богдан',role:'operator',role_title:'Менеджер',is_active:true,last_login_at:'2026-12-22T10:00:00Z'}]
function mount(page,start){
 const dom=new JSDOM('<div id="root"></div>',{url:'https://dashboard.example.test/',runScripts:'outside-only',pretendToBeVisual:true})
 const calls=[]
 dom.window.Headers=Headers;dom.window.scrollTo=()=>{};dom.window.__page=page;dom.window.__start=start
 dom.window.fetch=async(input)=>{
  const url=new URL(input,'https://dashboard.example.test');calls.push(url)
  if(url.pathname==='/api/customers')return response({items:customers,total:2,limit:50,offset:0,has_more:false})
  if(url.pathname==='/api/operators')return response(operators)
  return response({})
 }
 dom.window.eval(bundle)
 return {dom,calls,doc:dom.window.document}
}
const header=(doc,label)=>[...doc.querySelectorAll('th')].find(th=>th.textContent.trim()===label)
const where=doc=>doc.getElementById('where')?.textContent

test('sort values: parse, toggle, aria-sort and default kept out of the address',()=>{
 assert.deepEqual(parseSort('spent-desc'),{field:'spent',dir:'desc'})
 assert.deepEqual(parseSort('','created-desc'),{field:'created',dir:'desc'})
 assert.equal(nextSort('','spent',{fallback:'created-desc'}),'spent-desc')
 assert.equal(nextSort('spent-desc','spent',{fallback:'created-desc'}),'spent-asc')
 assert.equal(nextSort('created-asc','created',{fallback:'created-desc'}),'','повернення до типового порядку очищає адресу')
 assert.equal(nextSort('','login',{fallback:'login-asc',firstDir:'asc'}),'login-desc')
 assert.equal(ariaSort('','created','created-desc'),'descending')
 assert.equal(ariaSort('spent-asc','spent'),'ascending')
 assert.equal(ariaSort('spent-asc','orders'),'none')
})

test('client sorting: numbers, dates, Ukrainian names, empty values last, stable ties',()=>{
 const rows=[{id:1,name:'Яна',uses:2,at:null},{id:2,name:'андрій',uses:5,at:'2026-12-01'},{id:3,name:'Ґалина',uses:2,at:'2026-12-05'},{id:4,name:'Богдан',uses:0,at:'2026-11-01'}]
 const fields={name:r=>r.name,uses:r=>r.uses,at:r=>time(r.at)}
 assert.deepEqual(sortRows(rows,'name-asc',fields).map(r=>r.id),[2,4,3,1],'алфавіт з Ґ, без огляду на регістр')
 assert.deepEqual(sortRows(rows,'uses-desc',fields).map(r=>r.id),[2,1,3,4],'однакові значення — у вихідному порядку')
 assert.deepEqual(sortRows(rows,'at-asc',fields).map(r=>r.id),[4,2,3,1],'порожня дата — в кінці')
 assert.deepEqual(sortRows(rows,'at-desc',fields).map(r=>r.id),[3,2,4,1],'порожня дата — в кінці й за спаданням')
 assert.deepEqual(sortRows(rows,'',fields,'uses-asc').map(r=>r.id),[4,1,3,2])
 assert.equal(sortRows(rows,'unknown-asc',fields),rows,'невідоме поле не змінює список')
})

test('customers: header click sorts on the server and is kept in the address',async t=>{
 const {dom,calls,doc}=mount('customers','/customers');t.after(()=>dom.window.close())
 await waitFor(()=>header(doc,'Витрачено'))
 assert.equal(header(doc,'З нами з').getAttribute('aria-sort'),'descending','типовий порядок — нові згори')
 assert.equal(header(doc,'Витрачено').getAttribute('aria-sort'),'none')
 header(doc,'Витрачено').querySelector('button').click()
 await waitFor(()=>calls.some(u=>u.pathname==='/api/customers'&&u.searchParams.get('sort')==='spent-desc'))
 await waitFor(()=>header(doc,'Витрачено').getAttribute('aria-sort')==='descending')
 assert.equal(where(doc),'?sort=spent-desc')
 header(doc,'Витрачено').querySelector('button').click()
 await waitFor(()=>calls.some(u=>u.searchParams.get('sort')==='spent-asc'))
 const last=calls.filter(u=>u.pathname==='/api/customers').at(-1)
 assert.equal(last.searchParams.get('offset'),'0','зміна порядку повертає на першу сторінку')
 // Той самий порядок доступний і з випадного списку (на телефоні заголовків не видно).
 const select=doc.querySelector('.sort-select select')
 assert.equal(select.value,'spent-asc')
})

test('customers: unknown sort from an old link falls back to the default order',async t=>{
 const {dom,calls,doc}=mount('customers','/customers?sort=id;drop');t.after(()=>dom.window.close())
 await waitFor(()=>calls.some(u=>u.pathname==='/api/customers'))
 assert.equal(calls.find(u=>u.pathname==='/api/customers').searchParams.get('sort'),null)
 await waitFor(()=>header(doc,'З нами з'))
 assert.equal(header(doc,'З нами з').getAttribute('aria-sort'),'descending')
})

test('team table sorts in the browser by login, name and last sign-in',async t=>{
 const {dom,doc}=mount('operators','/operators');t.after(()=>dom.window.close())
 const logins=()=>[...doc.querySelectorAll('tbody tr')].map(tr=>tr.querySelector('td').textContent.trim())
 await waitFor(()=>logins().length===3)
 assert.deepEqual(logins(),['andrii','bohdan','yana'])
 assert.equal(header(doc,'Логін').getAttribute('aria-sort'),'ascending')
 header(doc,'Останній вхід').querySelector('button').click()
 await waitFor(()=>logins()[0]==='bohdan')
 assert.deepEqual(logins(),['bohdan','yana','andrii'],'хто ще не входив — у кінці')
 assert.equal(where(doc),'?sort=seen-desc')
 header(doc,'Імʼя').querySelector('button').click()
 await waitFor(()=>logins()[0]==='andrii')
 assert.deepEqual(logins(),['andrii','bohdan','yana'])
})
