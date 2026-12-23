// Етап 2: меню з групами, що згортаються, і швидкий пошук розділів (Ctrl+K).
import test from 'node:test'
import assert from 'node:assert/strict'
import {fileURLToPath} from 'node:url'
import {build} from 'esbuild'
import {JSDOM} from 'jsdom'
import {navigationFor,commandTargets,searchCommands,groupOfPath} from '../src/commerce.js'
import {SETTINGS_CATEGORIES} from '../src/settingsModel.js'
const root=fileURLToPath(new URL('../',import.meta.url))
const bundle=(await build({stdin:{contents:`import React from 'react';import {createRoot} from 'react-dom/client';import {MemoryRouter,Routes,Route,useLocation} from 'react-router-dom';import {CommandPalette,SideNavigation} from './src/components/Navigation';
function Where(){const l=useLocation();return <output id="where">{l.pathname+l.search}</output>}
const start=window.__start||'/';const role=window.__role||'admin'
createRoot(document.getElementById('root')).render(<MemoryRouter initialEntries={[start]}><nav><CommandPalette role={role}/><SideNavigation role={role} badges={{orders:3,support:2}}/></nav><Routes><Route path="*" element={<Where/>}/></Routes></MemoryRouter>);`,resolveDir:root,loader:'jsx'},bundle:true,write:false,format:'iife',jsx:'automatic',loader:{'.css':'empty'},define:{'process.env.NODE_ENV':'"test"'}})).outputFiles[0].text
async function waitFor(check){const until=Date.now()+3000;while(Date.now()<until){if(check())return;await new Promise(r=>setTimeout(r,15))}assert.ok(check(),String(check))}
function mount({start='/',role='admin',stored}={}){
 const dom=new JSDOM('<div id="root"></div>',{url:'https://dashboard.example.test/',runScripts:'outside-only',pretendToBeVisual:true})
 if(stored)dom.window.localStorage.setItem('dashboard:nav:collapsed',JSON.stringify(stored))
 dom.window.__start=start;dom.window.__role=role
 dom.window.eval(bundle)
 return dom
}
const doc=dom=>dom.window.document
const toggle=(dom,title)=>[...doc(dom).querySelectorAll('.nav-group-toggle')].find(b=>b.textContent.startsWith(title))
const where=dom=>doc(dom).getElementById('where')?.textContent
function type(dom,el,value){Object.getOwnPropertyDescriptor(dom.window.HTMLInputElement.prototype,'value').set.call(el,value);el.dispatchEvent(new dom.window.Event('input',{bubbles:true}))}
const key=(dom,el,k,extra={})=>el.dispatchEvent(new dom.window.KeyboardEvent('keydown',{key:k,bubbles:true,cancelable:true,...extra}))

test('menu groups put daily work first and system and help last',()=>{
 assert.deepEqual(navigationFor('admin').map(g=>g.title),['Робота','Каталог','Маркетинг','Сайт і SEO','Аналітика','Система','Довідка'])
 const work=navigationFor('operator')[0].items.map(i=>i.to)
 assert.deepEqual(work,['/','/orders','/support','/customers'])
 assert.ok(navigationFor('admin').find(g=>g.id==='catalog').items.some(i=>i.to==='/reviews'),'відгуки — поруч із товарами')
 // Ролі не змінились: менеджер не бачить адмінських розділів у новому меню.
 const manager=navigationFor('operator').flatMap(g=>g.items).map(i=>i.to)
 for(const hidden of ['/logs','/backups','/bots','/operators','/blog','/documents','/seo','/funnel'])assert.ok(!manager.includes(hidden),hidden)
 assert.equal(groupOfPath('admin','/orders/15'),'work')
 assert.equal(groupOfPath('admin','/catalog/products/3'),'catalog')
})

test('a collapsed group remembers its state, keeps badges visible and opens for the current page',async()=>{
 const dom=mount({start:'/promos',stored:['work','system']})
 await waitFor(()=>toggle(dom,'Робота'))
 const work=toggle(dom,'Робота')
 assert.equal(work.getAttribute('aria-expanded'),'false')
 assert.equal(work.querySelector('.badge').textContent,'5','згорнута група показує суму лічильників')
 assert.ok(doc(dom).getElementById('nav-group-work').hidden)
 // Група поточної сторінки розгорнута, навіть якщо її згорнули раніше.
 const marketing=toggle(dom,'Маркетинг')
 assert.equal(marketing.getAttribute('aria-expanded'),'true')
 assert.ok(marketing.disabled)
 work.click()
 await waitFor(()=>toggle(dom,'Робота').getAttribute('aria-expanded')==='true')
 assert.deepEqual(JSON.parse(dom.window.localStorage.getItem('dashboard:nav:collapsed')),['system'])
 dom.window.close()
})

test('search finds sections by name and synonyms and deep-links settings',()=>{
 const admin=commandTargets('admin',SETTINGS_CATEGORIES)
 assert.equal(searchCommands(admin,'промо')[0].to,'/promos')
 assert.equal(searchCommands(admin,'ттн')[0].to,'/orders')
 assert.equal(searchCommands(admin,'бекап')[0].to,'/backups')
 assert.ok(searchCommands(admin,'нова пошта').some(t=>t.to==='/settings?section=delivery'))
 assert.ok(admin.some(t=>t.to==='/settings?section=env'),'ENV — для системного адміністратора')
 assert.ok(!commandTargets('shop_admin',SETTINGS_CATEGORIES).some(t=>t.to==='/settings?section=env'))
 const manager=commandTargets('operator',SETTINGS_CATEGORIES).map(t=>t.to)
 assert.ok(!manager.includes('/logs') && !manager.some(t=>t.startsWith('/settings?')),'менеджер не бачить зайвого в пошуку')
 assert.deepEqual(searchCommands(admin,'zzzz'),[])
})

test('Ctrl+K opens the palette, arrows pick a result and Enter navigates',async()=>{
 const dom=mount({start:'/'})
 await waitFor(()=>doc(dom).querySelector('.nav-search'))
 await new Promise(r=>setTimeout(r,50))
 key(dom,doc(dom),'k',{ctrlKey:true})
 await waitFor(()=>doc(dom).querySelector('[role="dialog"]'))
 const input=doc(dom).querySelector('.palette-input')
 assert.equal(input.getAttribute('role'),'combobox')
 type(dom,input,'клієнт')
 await waitFor(()=>doc(dom).querySelector('[role="option"][aria-selected="true"]')?.textContent.includes('Клієнти'))
 key(dom,input,'Enter')
 await waitFor(()=>where(dom)==='/customers')
 assert.equal(doc(dom).querySelector('[role="dialog"]'),null,'після переходу вікно закривається')
 // Стрілки змінюють вибір, Escape закриває без переходу.
 doc(dom).querySelector('.nav-search').click()
 await waitFor(()=>doc(dom).querySelector('.palette-input'))
 const again=doc(dom).querySelector('.palette-input')
 type(dom,again,'налаштування')
 await waitFor(()=>doc(dom).querySelectorAll('[role="option"]').length>1)
 key(dom,again,'ArrowDown')
 await waitFor(()=>doc(dom).querySelectorAll('[role="option"]')[1].getAttribute('aria-selected')==='true')
 key(dom,doc(dom).querySelector('[role="dialog"]'),'Escape')
 await waitFor(()=>!doc(dom).querySelector('[role="dialog"]'))
 assert.equal(where(dom),'/customers')
 dom.window.close()
})
