import test from 'node:test'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
import {build} from 'esbuild'
import {JSDOM} from 'jsdom'
const root=fileURLToPath(new URL('../',import.meta.url))
const bundle=(await build({stdin:{contents:`import React from 'react';import {createRoot} from 'react-dom/client';import Funnel from './src/pages/Funnel';import {setSession} from './src/api';setSession({role:'admin',csrf_token:'x'});createRoot(document.getElementById('root')).render(<Funnel/>);`,resolveDir:root,loader:'jsx'},bundle:true,write:false,format:'iife',jsx:'automatic',loader:{'.css':'empty'},define:{'import.meta.env.VITE_API_URL':'""','process.env.NODE_ENV':'"test"'}})).outputFiles[0].text
async function waitFor(check){const until=Date.now()+3000;while(Date.now()<until){if(check())return;await new Promise(r=>setTimeout(r,15))}assert.ok(check())}
const steps=(n)=>['visit','view_item','add_to_cart','begin_checkout','purchase'].map((step,i)=>({step,label:step,visits:n-i,of_first:null,of_previous:null}))
const report=(channel)=>({channel,steps:steps(channel==='site'?10:6),days:[],sources:[],orders:channel==='site'?2:3,
 field_errors:channel==='miniapp'?[{field:'phone',label:'Телефон',visits:2,of_checkout:66.7}]:[],
 payments:[{channel:'miniapp',payment_method:'card',label:'Переказ на картку',orders:2,completed:1,cancelled:1,in_progress:0,completion:50}]})

test('funnel page switches channel and shows field errors and payment outcomes',async()=>{
 const dom=new JSDOM('<div id="root"></div>',{url:'https://dashboard.example.test/funnel',runScripts:'outside-only',pretendToBeVisual:true})
 const asked=[];dom.window.Headers=Headers
 dom.window.fetch=async(url)=>{const u=new URL(url);asked.push(u.searchParams.get('channel'));return new Response(JSON.stringify(report(u.searchParams.get('channel'))),{headers:{'content-type':'application/json'}})}
 const doc=dom.window.document
 const text=()=>doc.body.textContent
 try{
  dom.window.eval(bundle)
  await waitFor(()=>/Відвідали сайт/.test(text()))
  assert.match(text(),/Замовлень із каналу «Сайт» за цей період у базі: 2/)
  assert.match(text(),/Помилок ще немає/)
  ;[...doc.querySelectorAll('button')].find(b=>b.textContent==='Mini App').click()
  await waitFor(()=>/Відкрили Mini App/.test(text()))
  assert.deepEqual(asked,['site','miniapp'])
  const rows=[...doc.querySelectorAll('.funnel-table tbody tr')].map(r=>[...r.cells].map(c=>c.textContent))
  assert.ok(rows.some(r=>r.join('|')==='Телефон|2|66,7%'))
  assert.ok(rows.some(r=>r.join('|')==='Mini App|Переказ на картку|2|1|1|0|50%'))
  assert.equal(doc.querySelector('[aria-label="Канал"] [aria-pressed="true"]').textContent,'Mini App')
 }finally{dom.window.close()}
})
