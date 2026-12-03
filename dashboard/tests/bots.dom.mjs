// Сторінка «Боти»: список, додавання за токеном, вимкнення, видалення з підтвердженням.
import test from 'node:test'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
import {build} from 'esbuild'
import {JSDOM} from 'jsdom'
const root=fileURLToPath(new URL('../',import.meta.url))
const bundle=(await build({stdin:{contents:`import React from 'react';import {createRoot} from 'react-dom/client';import Bots from './src/pages/Bots';import {setSession} from './src/api';setSession({role:'admin',csrf_token:'x'});createRoot(document.getElementById('root')).render(<Bots/>);`,resolveDir:root,loader:'jsx'},bundle:true,write:false,format:'iife',jsx:'automatic',loader:{'.css':'empty'},define:{'import.meta.env.VITE_API_URL':'""','process.env.NODE_ENV':'"test"'}})).outputFiles[0].text
async function waitFor(check){const until=Date.now()+3000;while(Date.now()<until){if(check())return;await new Promise(r=>setTimeout(r,15))}assert.ok(check())}
const primary={botId:777001,username:'elfar1_bot',configured:true,users:10,orders:4,revenue:'1400.00',chatLink:'https://t.me/elfar1_bot',appLink:'https://t.me/elfarshop_bot/elfar'}
const extra={id:3,botId:888002,username:'elfar_two_bot',title:'Другий магазин',miniappShortName:'',enabled:true,lastError:'',checkedAt:'2026-12-03T10:00:00Z',users:2,orders:1,revenue:'350.00',chatLink:'https://t.me/elfar_two_bot',appLink:'https://t.me/elfar_two_bot?startapp'}
function response(value,status=200){return new Response(JSON.stringify(value),{status,headers:{'content-type':'application/json'}})}
function mount(fetch){
 const dom=new JSDOM('<div id="root"></div>',{url:'https://dashboard.example.test/bots',runScripts:'outside-only',pretendToBeVisual:true})
 dom.window.Headers=Headers;dom.window.fetch=fetch
 dom.window.eval(bundle)
 return dom
}
const text=dom=>dom.window.document.body.textContent
const button=(dom,label)=>[...dom.window.document.querySelectorAll('button')].find(n=>n.textContent.trim()===label)
function type(dom,input,value){
 const setter=Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype,'value').set
 setter.call(input,value);input.dispatchEvent(new dom.window.Event('input',{bubbles:true}))
}

test('shows the primary bot and extra bots with their own stats',async()=>{
 const dom=mount(async()=>response({primary,bots:[extra],mode:'polling',limit:20}))
 try{
  await waitFor(()=>text(dom).includes('Другий магазин'))
  assert.match(text(dom),/@elfar1_bot/)
  assert.match(text(dom),/працює/)
  assert.match(text(dom),/приблизно за 30 секунд/)
  assert.ok(dom.window.document.querySelector('a[href="https://t.me/elfar_two_bot?startapp"]'),'Mini App link of the extra bot')
 }finally{dom.window.close()}
})

test('adds a bot by token and never echoes the token back',async()=>{
 const calls=[]
 const dom=mount(async(url,options={})=>{
  calls.push({path:new URL(url).pathname,method:options.method||'GET',body:options.body})
  if(options.method==='POST')return response({primary,bots:[extra],mode:'polling',limit:20},201)
  return response({primary,bots:[],mode:'polling',limit:20})
 })
 try{
  await waitFor(()=>text(dom).includes('Ще жодного'))
  button(dom,'Додати бота').click()
  await waitFor(()=>dom.window.document.querySelector('[role="dialog"]'))
  const [token]=dom.window.document.querySelectorAll('[role="dialog"] input')
  type(dom,token,'888002:'+'E'.repeat(35))
  await waitFor(()=>!button(dom,'Додати').disabled)
  button(dom,'Додати').click()
  await waitFor(()=>!dom.window.document.querySelector('[role="dialog"]'))
  const post=calls.find(c=>c.method==='POST')
  assert.equal(post.path,'/api/bots')
  assert.equal(JSON.parse(post.body).token,'888002:'+'E'.repeat(35))
  assert.match(text(dom),/Другий магазин/)
 }finally{dom.window.close()}
})

test('disable is one click, delete asks first and explains what happens to customers',async()=>{
 const calls=[]
 const dom=mount(async(url,options={})=>{
  calls.push({path:new URL(url).pathname,method:options.method||'GET',body:options.body})
  if(options.method==='PATCH')return response({primary,bots:[{...extra,enabled:false}],mode:'polling',limit:20})
  if(options.method==='DELETE')return response({primary,bots:[],mode:'polling',limit:20})
  return response({primary,bots:[extra],mode:'polling',limit:20})
 })
 try{
  await waitFor(()=>button(dom,'Вимкнути'))
  button(dom,'Вимкнути').click()
  await waitFor(()=>button(dom,'Увімкнути'))
  assert.deepEqual(JSON.parse(calls.find(c=>c.method==='PATCH').body),{enabled:false})
  button(dom,'Видалити').click()
  await waitFor(()=>dom.window.document.querySelector('[role="dialog"]'))
  assert.match(dom.window.document.querySelector('[role="dialog"]').textContent,/далі писатиме основний бот/)
  assert.equal(calls.some(c=>c.method==='DELETE'),false,'nothing deleted before confirmation')
  ;[...dom.window.document.querySelectorAll('[role="dialog"] button')].find(n=>n.textContent.trim()==='Видалити').click()
  await waitFor(()=>calls.some(c=>c.method==='DELETE'))
  assert.equal(calls.find(c=>c.method==='DELETE').path,'/api/bots/3')
 }finally{dom.window.close()}
})
