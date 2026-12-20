// Сховище зображень: «паки» (папки), завантаження в папку поля, діагностика й розсортування.
import test from 'node:test'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
import {build} from 'esbuild'
import {JSDOM} from 'jsdom'
const root=fileURLToPath(new URL('../',import.meta.url))
const bundle=(await build({stdin:{contents:`import React,{useState} from 'react';import {createRoot} from 'react-dom/client';import ImageField from './src/components/ImageField';import {ToastProvider} from './src/components/ui';import {setSession} from './src/api';setSession({role:'admin',csrf_token:'x'});function Host(){const [v,setV]=useState('');return <ToastProvider><ImageField folder="products" label="Фото" value={v} onChange={setV}/><output id="value">{v}</output></ToastProvider>}createRoot(document.getElementById('root')).render(<Host/>);`,resolveDir:root,loader:'jsx'},bundle:true,write:false,format:'iife',jsx:'automatic',loader:{'.css':'empty'},define:{'import.meta.env.VITE_API_URL':'""','process.env.NODE_ENV':'"test"'}})).outputFiles[0].text
async function waitFor(check,label='not ready'){const until=Date.now()+3000;while(Date.now()<until){if(check())return;await new Promise(r=>setTimeout(r,15))}assert.ok(check(),label)}
const response=(value,status=200)=>new Response(JSON.stringify(value),{status,headers:{'content-type':'application/json'}})
const folders=[{key:'products',label:'Товари',files:2,bytes:400000},{key:'blog',label:'Блог',files:0,bytes:0},{key:'unsorted',label:'Нерозсортовані',files:3,bytes:9000000}]
const file=(path)=>({name:path.split('/').pop(),path,folder:path.includes('/')?path.split('/')[0]:'',url:'/media/'+path,sizeBytes:200000,uploadedAt:'2026-12-20T10:00:00Z'})

test('library opens on the field folder, switches packs, picks a file; admin sorts old files in batches',async()=>{
 const calls=[];let round=0
 const dom=new JSDOM('<div id="root"></div>',{url:'https://dashboard.example.test/catalog',runScripts:'outside-only',pretendToBeVisual:true})
 dom.window.Headers=Headers;dom.window.confirm=()=>true
 dom.window.fetch=async(url,options={})=>{
  const u=new URL(url),method=options.method||'GET';calls.push({path:u.pathname,method,search:u.search})
  if(u.pathname==='/api/media'&&method==='GET'){const f=u.searchParams.get('folder');return response({files:f==='products'?[file('products/elf-0123456789ab.jpg')]:f==='unsorted'?[file('old-aaaaaaaaaaaa.jpg')]:[],folders,total:1,storedTotal:5,totalBytes:9400000,has_more:false})}
  if(u.pathname==='/api/media/diagnostics')return response({folders,unsorted:{files:3,bytes:9000000},total:{files:5,bytes:9400000},missing:[],missing_count:0,orphans:[],orphans_count:1,oversized:[],oversized_count:2,broken:[],broken_count:0,duplicates:[],duplicates_count:0,telegram_only:1,pending:4})
  if(u.pathname==='/api/media/reorganize'){round++;return response({moved:round===1?2:1,imported:round===2?1:0,broken:[],before:6000000,after:900000,rewritten:3,items:[],remaining:round===1?2:0,done:round===2})}
  return response({detail:'no'},404)
 }
 dom.window.eval(bundle)
 const doc=dom.window.document
 const btn=label=>[...doc.querySelectorAll('button')].find(n=>n.textContent.trim().startsWith(label))
 try{
  await waitFor(()=>btn('Обрати зі сховища'))
  assert.match(doc.body.textContent,/зберігається в папці «Товари»/)
  btn('Обрати зі сховища').click()
  await waitFor(()=>doc.querySelector('.image-pack[aria-selected="true"]'),'packs')
  assert.equal(doc.querySelector('.image-pack[aria-selected="true"] strong').textContent,'Товари')
  assert.equal(calls.find(c=>c.path==='/api/media').search.includes('folder=products'),true)
  assert.ok([...doc.querySelectorAll('.image-pack strong')].some(n=>n.textContent==='Нерозсортовані'))
  ;[...doc.querySelectorAll('.image-pack')].find(n=>n.textContent.includes('Нерозсортовані')).click()
  await waitFor(()=>doc.querySelector('[aria-label="Вибрати old-aaaaaaaaaaaa.jpg"]'),'unsorted pack')
  btn('Діагностика').click()
  await waitFor(()=>btn('Стиснути й розсортувати (4)'),'diagnostics')
  assert.match(doc.querySelector('.media-service').textContent,/Фото товарів лише в Telegram1/)
  btn('Стиснути й розсортувати (4)').click()
  await waitFor(()=>/Розсортовано: 3 · з Telegram: 1 · лишилось: 0/.test(doc.querySelector('.media-service-progress')?.textContent||''),'progress')
  assert.equal(calls.filter(c=>c.path==='/api/media/reorganize').length,2)
  ;[...doc.querySelectorAll('.image-pack')].find(n=>n.textContent.includes('Товари')).click()
  await waitFor(()=>doc.querySelector('[aria-label="Вибрати elf-0123456789ab.jpg"]'))
  doc.querySelector('[aria-label="Вибрати elf-0123456789ab.jpg"]').click()
  await waitFor(()=>doc.getElementById('value').textContent==='/media/products/elf-0123456789ab.jpg')
 }finally{dom.window.close()}
})
