import test from 'node:test'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
import {build} from 'esbuild'
import {JSDOM} from 'jsdom'
const root=fileURLToPath(new URL('../',import.meta.url))
const bundle=(await build({stdin:{contents:`import React from 'react';import {createRoot} from 'react-dom/client';import EnvironmentManager from './src/components/settings/EnvironmentManager';import {ToastProvider} from './src/components/ui';import {setSession} from './src/api';setSession({role:'sysadmin',csrf_token:'x'});createRoot(document.getElementById('root')).render(<ToastProvider><EnvironmentManager/></ToastProvider>);`,resolveDir:root,loader:'jsx'},bundle:true,write:false,format:'iife',jsx:'automatic',loader:{'.css':'empty'},define:{'import.meta.env.VITE_API_URL':'""','process.env.NODE_ENV':'"test"'}})).outputFiles[0].text
async function waitFor(check){const until=Date.now()+3000;while(Date.now()<until){if(check())return;await new Promise(r=>setTimeout(r,15))}assert.ok(check())}
const item=(field,extra={})=>({field,key:field.toUpperCase(),group:'telegram',label:field,hint:'',type:'text',secret:false,generate:false,locked:false,locked_reason:'',danger:'',options:null,range:null,value:'',set:false,source:'default',pending:false,...extra})
const state={groups:[{id:'telegram',title:'Telegram і бот',description:''},{id:'payments',title:'Оплата карткою онлайн',description:''}],
 items:[item('bot_token',{type:'secret',secret:true,value:null,set:false}),item('bot_username'),
  item('payment_provider',{group:'payments',options:['','liqpay','wayforpay','monobank'],extra:true}),
  item('liqpay_private_key',{group:'payments',type:'secret',secret:true,value:null,set:true,source:'panel',extra:true})],
 revision:'r1',pending:[],supervised:true,disabled:false,can_rollback:false,history:[]}
function response(value,status=200){return new Response(JSON.stringify(value),{status,headers:{'content-type':'application/json'}})}
const button=(dom,text)=>[...dom.window.document.querySelectorAll('button')].find(n=>n.textContent.includes(text))

test('bot connection: new token is checked before saving and fills BOT_USERNAME',async()=>{
 const dom=new JSDOM('<div id="root"></div>',{url:'https://dashboard.accordniche.pp.ua/settings',runScripts:'outside-only',pretendToBeVisual:true})
 const calls=[];dom.window.Headers=Headers
 dom.window.fetch=async(url,options={})=>{
  const path=new URL(url).pathname;calls.push({path,method:options.method||'GET',body:options.body})
  if(path.endsWith('/check-bot'))return response({ok:true,username:'accord_shop_bot',name:'Accord',link:'https://t.me/accord_shop_bot'})
  if(path.endsWith('/apply'))return response({restarting:true,message:'Сервіси перезапускаються'})
  if(options.method==='PUT')return response({...state,pending:['BOT_TOKEN','BOT_USERNAME']})
  return response(state)
 }
 try{
  dom.window.eval(bundle)
  await waitFor(()=>dom.window.document.body.textContent.includes('Підключення бота'))
  const doc=dom.window.document
  assert.match(doc.body.textContent,/токен не задано/)
  assert.ok(button(dom,'Перевірити бота').disabled,'без токена перевіряти нічого')
  // Секрет LiqPay: лише стан, значення немає навіть у DOM
  assert.equal([...doc.querySelectorAll('input')].some(i=>i.value&&i.type==='password'),false)
  const provider=doc.querySelector('#env-payment_provider')
  assert.ok([...provider.options].some(o=>o.textContent==='— вимкнено —'))
  // Новий токен у чернетці → перевірка саме його
  ;[...doc.querySelectorAll('.env-row')].find(r=>r.textContent.includes('BOT_TOKEN')).querySelector('button').click()
  await waitFor(()=>doc.querySelector('#env-bot_token'))
  const input=doc.querySelector('#env-bot_token')
  const setter=Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype,'value').set
  setter.call(input,'123456789:'+'A'.repeat(35));input.dispatchEvent(new dom.window.Event('input',{bubbles:true}))
  await waitFor(()=>button(dom,'Перевірити новий токен'))
  button(dom,'Перевірити новий токен').click()
  await waitFor(()=>doc.body.textContent.includes('@accord_shop_bot'))
  const check=calls.find(c=>c.path.endsWith('/check-bot'))
  assert.equal(check.method,'POST');assert.match(check.body,/123456789:A/)
  button(dom,'Підставити BOT_USERNAME').click()
  await waitFor(()=>doc.querySelector('#env-bot_username').value==='accord_shop_bot')
  assert.match(doc.body.textContent,/Змін у чернетці: 2/)
  assert.equal(calls.some(c=>c.method==='PUT'),false,'перевірка нічого не зберігає')
  // Збереження одразу застосовує: інакше токен лежить у файлі, а бот і Mini App без нього
  button(dom,'Перевірити й зберегти').click()
  await waitFor(()=>doc.querySelector('#env-confirm-form'))
  const apply=[...doc.querySelectorAll('.env-agree')].find(l=>l.textContent.includes('Одразу застосувати')).querySelector('input')
  assert.equal(apply.checked,true,'застосування увімкнено за замовчуванням')
  const password=doc.querySelector('.env-password input')
  const confirm=['qa','confirm',Date.now()].join('-')
  setter.call(password,confirm);password.dispatchEvent(new dom.window.Event('input',{bubbles:true}))
  await waitFor(()=>!button(dom,'Зберегти')?.disabled)
  doc.querySelector('#env-confirm-form').dispatchEvent(new dom.window.Event('submit',{bubbles:true,cancelable:true}))
  await waitFor(()=>calls.some(c=>c.path.endsWith('/apply')))
  const put=calls.findIndex(c=>c.method==='PUT'),applied=calls.findIndex(c=>c.path.endsWith('/apply'))
  assert.ok(put>=0&&applied>put,'спершу зберегти, потім застосувати')
  assert.ok(calls[applied].body.includes(confirm),'той самий пароль підтверджує й застосування')
 }finally{dom.window.close()}
})
