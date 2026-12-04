// Панель → «Сайт»: блог (чернетка, конфлікт версій) і документи (збереження, шаблон).
import test from 'node:test'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
import {build} from 'esbuild'
import {JSDOM} from 'jsdom'
import {navigationFor} from '../src/commerce.js'
import {canAccessPage} from '../src/roles.js'
const root=fileURLToPath(new URL('../',import.meta.url))
const bundleFor=async page=>(await build({stdin:{contents:`import React from 'react';import {createRoot} from 'react-dom/client';import Page from './src/pages/${page}';import {ToastProvider} from './src/components/ui';import {setSession} from './src/api';setSession({role:'admin',csrf_token:'x'});createRoot(document.getElementById('root')).render(<ToastProvider><Page/></ToastProvider>);`,resolveDir:root,loader:'jsx'},bundle:true,write:false,format:'iife',jsx:'automatic',loader:{'.css':'empty'},define:{'import.meta.env.VITE_API_URL':'""','process.env.NODE_ENV':'"test"'}})).outputFiles[0].text
const blogBundle=await bundleFor('Blog'),docsBundle=await bundleFor('Documents')
async function waitFor(check){const until=Date.now()+3000;while(Date.now()<until){if(check())return;await new Promise(r=>setTimeout(r,15))}assert.ok(check())}
const response=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{'content-type':'application/json'}})
function mount(bundle,path,fetch){
 const dom=new JSDOM('<div id="root"></div>',{url:'https://dashboard.example.test'+path,runScripts:'outside-only',pretendToBeVisual:true})
 dom.window.Headers=Headers;dom.window.fetch=fetch;dom.window.confirm=()=>true
 dom.window.eval(bundle)
 return dom
}
const text=dom=>dom.window.document.body.textContent
const button=(dom,label)=>[...dom.window.document.querySelectorAll('button')].find(n=>n.textContent.trim()===label)
function type(dom,el,value){
 const proto=el.tagName==='TEXTAREA'?dom.window.HTMLTextAreaElement.prototype:el.tagName==='SELECT'?dom.window.HTMLSelectElement.prototype:dom.window.HTMLInputElement.prototype
 Object.getOwnPropertyDescriptor(proto,'value').set.call(el,value);el.dispatchEvent(new dom.window.Event(el.tagName==='SELECT'?'change':'input',{bubbles:true}))
}
const post={id:4,slug:'yak-obraty',title:'Як обрати под-систему',excerpt:'Гід',rubric:'Поради',body:'## Крок\n\nТекст статті достатньої довжини.',cover_url:'',cover_alt:'',author_name:'Редакція ELFAR',status:'draft',published_at:null,seo_title:'',seo_description:'',version:2}

test('site section is in navigation for administrators only',()=>{
 const links=role=>navigationFor(role).flatMap(g=>g.items).map(i=>i.to)
 assert.ok(links('shop_admin').includes('/blog') && links('shop_admin').includes('/documents'))
 assert.ok(!links('operator').includes('/blog') && !canAccessPage('operator','/documents'))
})

test('blog lists posts, publishes a draft with the current version, and recovers from a version conflict',async()=>{
 const calls=[];let conflict=false
 const dom=mount(blogBundle,'/blog',async(url,options={})=>{
  const path=new URL(url).pathname,method=options.method||'GET'
  calls.push({path,method,body:options.body&&JSON.parse(options.body)})
  if(path==='/api/settings')return response({site_url:'https://elfar.example'})
  if(path==='/api/blog/posts'&&method==='GET')return response({items:[{...post,updated_at:'2026-12-04T10:00:00Z'}],total:1})
  if(path==='/api/blog/posts/4'&&method==='GET')return response({...post,version:conflict?3:2,body:conflict?'Чужа редакція тексту статті':post.body})
  if(path==='/api/blog/posts/4'&&method==='PUT'){conflict=true;return response({detail:'Статтю вже змінено. Збережіть свій текст і завантажте поточну версію.'},409)}
  return response({detail:'no'},404)
 })
 try{
  await waitFor(()=>text(dom).includes('Як обрати под-систему'))
  assert.match(text(dom),/Чернетка/)
  button(dom,'Редагувати').click()
  await waitFor(()=>dom.window.document.querySelector('[aria-label="Текст статті"]'))
  type(dom,dom.window.document.querySelector('[aria-label="Стан"]'),'published')
  type(dom,dom.window.document.querySelector('[aria-label="Текст статті"]'),'Мій новий текст статті для публікації')
  await waitFor(()=>button(dom,'Зберегти й опублікувати'))
  button(dom,'Зберегти й опублікувати').click()
  await waitFor(()=>button(dom,'Завантажити поточну версію та зберегти мій текст окремо'))
  const put=calls.find(c=>c.method==='PUT')
  assert.equal(put.body.version,2);assert.equal(put.body.status,'published')
  button(dom,'Завантажити поточну версію та зберегти мій текст окремо').click()
  await waitFor(()=>dom.window.document.querySelector('[aria-label="Попередній текст"]'))
  assert.equal(dom.window.document.querySelector('[aria-label="Попередній текст"]').value,'Мій новий текст статті для публікації')
  assert.equal(dom.window.document.querySelector('[aria-label="Текст статті"]').value,'Чужа редакція тексту статті')
 }finally{dom.window.close()}
})

test('documents save the edited text, preview renders markdown without HTML, and warn about missing seller details',async()=>{
 const calls=[]
 const doc=(key,title,body)=>({key,title,legal:['offer','privacy','terms'].includes(key),body,is_default:true,updated_at:null,updated_by:null})
 const dom=mount(docsBundle,'/documents',async(url,options={})=>{
  const path=new URL(url).pathname,method=options.method||'GET'
  const body=options.body&&JSON.parse(options.body);calls.push({path,method,body})
  if(path==='/api/settings')return response({site_url:'https://elfar.example/'})
  if(path==='/api/documents')return response({items:[doc('offer','Публічна оферта','## 1\n\n{{SELLER_NAME}}\n'),doc('delivery','Доставка','## Доставка\n')],seller_ready:false,defaults:{offer:'## 1\n\n{{SELLER_NAME}}\n',delivery:'## Доставка\n'}})
  if(path==='/api/documents/offer/preview')return response({body:'## Розділ\n\n**ФОП Тест** <img src=x onerror=alert(1)>'})
  if(path==='/api/documents/offer'&&method==='PUT')return response({...doc('offer','Публічна оферта',body.body),is_default:false,updated_at:'2026-12-04T10:00:00Z',updated_by:'QA'})
  return response({detail:'no'},404)
 })
 try{
  await waitFor(()=>text(dom).includes('Бракує реквізитів'))
  assert.ok(dom.window.document.querySelector('a[href="https://elfar.example/offer"]'))
  type(dom,dom.window.document.querySelector('[aria-label="Текст: Публічна оферта"]'),'## Оферта\n\nНовий текст')
  button(dom,'Зберегти й опублікувати').click()
  await waitFor(()=>text(dom).includes('Власна редакція'))
  assert.equal(calls.find(c=>c.method==='PUT').body.body,'## Оферта\n\nНовий текст')
  button(dom,'Як побачить покупець').click()
  await waitFor(()=>dom.window.document.querySelector('.blog-prose strong'))
  assert.equal(dom.window.document.querySelector('.blog-prose strong').textContent,'ФОП Тест')
  assert.equal(dom.window.document.querySelector('.blog-prose img'),null)
  button(dom,'Доставка').click()
  await waitFor(()=>dom.window.document.querySelector('[aria-label="Текст: Доставка"]'))
 }finally{dom.window.close()}
})
