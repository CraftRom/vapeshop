import {inventoryState,INVENTORY,SITE_ISSUES} from '../commerce'
import { Fragment, useCallback, useEffect, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useProductImage } from '../components/catalog/useProductImage'
import NewProductModal from '../components/catalog/NewProductModal'
import TaxonomyManager from '../components/catalog/TaxonomyManager'

import { api, isAdmin } from '../api'
import { useFilters } from '../components/useFilters'
import { Empty, ErrorBar, Field, Loading, Modal, confirmPurge, money, useToast } from '../components/ui'
import { HelpLink, PageHeader } from '../components/page'
import { groupConsecutive, plural } from '../grouping'

const SORT_OPTIONS = [
  ['name-asc', 'За назвою (А → Я)'],
  ['name-desc', 'За назвою (Я → А)'],
  ['stock-asc', 'Залишок: спочатку менше'],
  ['stock-desc', 'Залишок: спочатку більше'],
  ['price-asc', 'Ціна: спочатку дешевші'],
  ['price-desc', 'Ціна: спочатку дорожчі'],
  // Сервер ставить товари категоріями (як на вітрині); панель додає заголовки груп.
  ['category-asc', 'За категоріями'],
]

function ProductThumb({ product }) {
  const [image] = useProductImage(product)
  const [failed, setFailed] = useState(false)
  useEffect(() => setFailed(false), [image])
  const initials = product.name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0])
    .join('')
    .toUpperCase()

  if (!image || failed) {
    return (
      <div className="catalog-thumb catalog-thumb-fallback" aria-hidden="true">
        {initials || '•'}
      </div>
    )
  }

  return (
    <img
      className="catalog-thumb"
      src={image}
      alt=""
      loading="lazy"
      onError={() => setFailed(true)}
    />
  )
}

function ProductStatus({product}) {
  const state=inventoryState(product)
  return <span className={'catalog-status '+state.tone}>{state.label}</span>
}

function paginationNumbers(current, total) {
  if (total <= 3) return Array.from({ length: total }, (_, index) => index + 1)
  const start = Math.max(1, Math.min(current - 1, total - 2))
  return [start, start + 1, start + 2]
}

const IMPORT_JOB_KEY = 'elfar:catalog-import-job'
const importJobId = () => { try { return sessionStorage.getItem(IMPORT_JOB_KEY) || '' } catch { return '' } }
const rememberImportJob = (id) => { try { id ? sessionStorage.setItem(IMPORT_JOB_KEY, id) : sessionStorage.removeItem(IMPORT_JOB_KEY) } catch {} }

function ImportProductsModal({ onClose, onDone }) {
  const [file, setFile] = useState(null)
  const [mode, setMode] = useState('upsert')
  const [prices, setPrices] = useState('none')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [result, setResult] = useState(null)
  // A02: the server applies rows in a durable background job; the modal
  // follows its progress and resumes after a reload of the page.
  const [job, setJob] = useState(null)
  const running = job && (job.status === 'queued' || job.status === 'running')
  const done = useRef(onDone)
  done.current = onDone
  const settle = useCallback((next) => {
    setJob(next)
    if (next.status === 'done') { setResult(next.result); rememberImportJob(''); done.current() }
    if (next.status === 'failed') { setError('Імпорт не завершено: ' + (next.error || 'невідома помилка') + '. Уже оброблені рядки збережено.'); rememberImportJob('') }
  }, [])
  useEffect(() => {
    const id = importJobId()
    if (id) api.products.importStatus(id).then(settle).catch(() => rememberImportJob(''))
  }, [settle])
  useEffect(() => {
    if (!running) return undefined
    const timer = setTimeout(() => { api.products.importStatus(job.job_id).then(settle).catch((e) => setError(e.message)) }, 1500)
    return () => clearTimeout(timer)
  }, [job, running, settle])
  const run = async (force = false) => {
    if (!file) return
    if (file.size > 10 * 1024 * 1024) { setError('Файл завеликий (максимум 10 МіБ)'); return }
    setBusy(true); setError(''); setResult(null); setJob(null)
    try {
      const form=new FormData(); form.append('file',file); form.append('mode',mode); form.append('prices',prices)
      // Repeating the same request returns the stored receipt; re-applying stock needs an explicit choice.
      if (force) form.append('force','true')
      const res=await api.products.importXlsx(form)
      if (res.replayed) { setResult(res); onDone() }
      else { rememberImportJob(res.job_id); settle(res) }
    } catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  return <Modal title="Імпорт товарів із SalesDrive" onClose={onClose} footer={<><button className="btn ghost" onClick={onClose}>Закрити</button><button className="btn" disabled={!file||busy||running} onClick={() => run(false)}>{busy?'Надсилаю…':running?'Імпортується…':'Імпортувати'}</button></>}>
    <div className="stack">
      <ErrorBar error={error}/>
      <Field label="XLSX файл" hint="Стандартний експорт товарів SalesDrive, до 10 МіБ."><input className="input" type="file" accept=".xlsx" onChange={e=>setFile(e.target.files?.[0]||null)}/></Field>
      <Field label="Що робити з товарами">
        <select className="input" value={mode} onChange={e=>setMode(e.target.value)}><option value="add">Тільки додавати нові</option><option value="update">Тільки оновлювати наявні</option><option value="upsert">Додати нові + перезаписати наявні</option></select>
      </Field>
      <Field label="Ціни" hint="За замовчуванням ціни в нашій базі взагалі не змінюються.">
        <select className="input" value={prices} onChange={e=>setPrices(e.target.value)}><option value="none">Не імпортувати ціни</option><option value="regular">Тільки звичайна ціна</option><option value="discount">Ціна зі знижкою + звичайна в поле «Стара ціна»</option><option value="both">Обидві ціни</option></select>
      </Field>
      <div className="muted">Товари звіряються за системним SKU або зовнішнім артикулом. Кожен новий товар отримує автоматичний SKU стандарту ELF-ГГГГ-НННННН-К (старі артикули теж знаходяться); при оновленні артикул зберігається. Колонка «Категорія» старого експорту SalesDrive стає субкатегорією. Новий товар без імпорту ціни створюється прихованим з ціною 0, щоб випадково не потрапити у продаж.</div>
      {running && <div className="card" role="status"><strong>{job.status === 'queued' ? 'Імпорт у черзі' : 'Імпортуємо товари'}</strong><div>Оброблено {job.rows_done} із {job.rows_total} рядків. Вікно можна закрити: імпорт продовжиться на сервері.</div><progress max={job.rows_total || 1} value={job.rows_done}/></div>}
      {result?.replayed && <div className="card warn" role="status"><strong>Цей самий файл уже імпортовано{result.imported_at ? ' ' + new Date(result.imported_at).toLocaleString('uk-UA') : ''}.</strong><div>Повтор не застосовано: залишки з файла перезаписали б продажі, зроблені після імпорту. Нижче — підсумок того імпорту.</div><button className="btn ghost small" disabled={busy} onClick={() => { if (window.confirm('Застосувати файл ще раз? Залишки й дані товарів знову будуть перезаписані значеннями з файла.')) run(true) }}>Застосувати ще раз</button></div>}
      {result && <div className="card"><strong>Готово</strong><div>Рядків: {result.rows} · додано: {result.created} · оновлено: {result.updated} · пропущено: {result.skipped}</div><div>Згенеровано SKU: {result.sku_generated} · змінено цін: {result.prices_changed}</div>{result.errors?.length>0 && <div className="bad">Помилок: {result.errors.length}. Перший рядок: {result.errors[0].row} — {result.errors[0].error}</div>}</div>}
    </div>
  </Modal>
}

/** Артикули, що не відповідають стандарту ELF-ГГГГ-НННННН-К. */
function SkuAuditModal({ report, onClose, onFixed }) {
  const notify = useToast()
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const fix = async () => {
    if (busy || !window.confirm(`Привести ${report.count} артикул(ів) до стандарту? Старі артикули залишаться як псевдоніми: пошук та імпорт знаходитимуть товари й за ними.`)) return
    setBusy(true); setError('')
    try { const res = await api.products.skuFix(); notify(`Виправлено артикулів: ${res.fixed}`); onFixed() }
    catch (e) { setError(e.message) } finally { setBusy(false) }
  }
  return <Modal title="Перевірка артикулів" onClose={onClose} footer={<><button className="btn ghost" onClick={onClose}>Закрити</button>{isAdmin() && report.count > 0 && <button className="btn" disabled={busy} onClick={fix}>{busy ? 'Виправляємо…' : `Виправити всі (${report.count})`}</button>}</>}>
    <div className="stack">
      <ErrorBar error={error} />
      <div className="muted">Стандарт: <code>ELF-ГГГГ-НННННН-К</code> — код групи, номер товару й контрольна цифра (приклад <code>{report.example}</code>). Контрольна цифра ловить помилку в одній цифрі під час ручного введення. <HelpLink topic="sku">Розшифровка артикула</HelpLink></div>
      {report.count === 0 ? <div className="card" role="status">Усі артикули відповідають стандарту.</div> : <>
        {!isAdmin() && <div className="card warn" role="status">Виправити артикули може адміністратор.</div>}
        <div className="sku-audit-list">{report.items.map((item) => <div className="sku-audit-row" key={item.id}>
          <div><strong>{item.name}</strong><div className="muted">{item.problem}</div></div>
          <div className="mono"><s>{item.sku || '—'}</s> → {item.proposed}</div>
        </div>)}</div>
        {report.count > report.items.length && <div className="muted">Показано {report.items.length} із {report.count}.</div>}
      </>}
    </div>
  </Modal>
}

export default function Catalog() {
  const location = useLocation(), navigate = useNavigate()
  const catalogBack = location.pathname + location.search
  const loadSequence = useRef(0)
  const notify = useToast()
  const [categories, setCategories] = useState([])
  const [subcategories, setSubcategories] = useState([])
  const [products, setProducts] = useState(null)
  // Категорія, пошук і сортування живуть в адресі: менеджер може
  // повернутися зі сторінки товару або надіслати колезі саме цей відбір.
  const [{ category, subcategory, feature, search, sort, inventory, page:rawPage, pageSize:rawSize }, setQuery, resetFilters] = useFilters(
    { category: '', subcategory: '', feature: '', search: '', sort: 'name-asc',inventory:'',page:1,pageSize:20 },
  )
  const filter = category
  const setFilter = (value) => setQuery('category', value)
  const setSearch = (value) => setQuery('search', value)
  const setSort = (value) => setQuery('sort', value)

  const [error, setError] = useState('')
  const [editing, setEditing] = useState(null)
  const [managingCategories, setManagingCategories] = useState(false)
  const [importing, setImporting] = useState(false)
  const pageSize=[10,20,50].includes(Number(rawSize))?Number(rawSize):20
  const page=Number.isSafeInteger(Number(rawPage))?Math.min(20000,Math.max(1,Number(rawPage))):1
  const setPage=value=>setQuery('page',typeof value==='function'?value(page):value)
  const setPageSize=value=>setQuery('pageSize',value)
  const [total,setTotal]=useState(null)
  const [attention,setAttention]=useState(0)
  const [skuReport,setSkuReport]=useState(null)
  const [skuOpen,setSkuOpen]=useState(false)
  const loadSku=useCallback(()=>api.products.skuAudit().then(setSkuReport).catch(()=>setSkuReport(null)),[])
  useEffect(()=>{loadSku()},[loadSku])
  const [loading,setLoading]=useState(true)
  const [loadedKey,setLoadedKey]=useState('')
  const [failedKey,setFailedKey]=useState('')
  const queryKey=JSON.stringify([filter,subcategory,feature,search,inventory,sort,page,pageSize])
  const currentProducts=loadedKey===queryKey?products:null
  const currentError=failedKey===queryKey?error:''
  const [selected, setSelected] = useState(() => new Set())
  const [bulkAction, setBulkAction] = useState('')
  const [bulkBusy, setBulkBusy] = useState(false)
  const stockQueueRef = useRef(new Map())

  const load = useCallback(async () => {
    const sequence = ++loadSequence.current
    setError('');setFailedKey('');setLoading(true)
    try {
      const [cats, subs, prods, quality] = await Promise.all([
        api.categories.list(), api.subcategories.list(),
        api.products.list({ category_id: filter || undefined, subcategory_id: subcategory || undefined, search: search || undefined, is_new: feature === 'new' ? true : undefined, is_sale: feature === 'sale' ? true : undefined, uncategorized: feature === 'ungrouped' ? true : undefined, inventory:inventory || undefined,sort,paginated:true,limit:pageSize,offset:(page-1)*pageSize }),
        api.products.quality().catch(() => null),
      ])
      if (sequence !== loadSequence.current) return
      setCategories(cats); setSubcategories(subs); setAttention(quality?.attention ?? 0)
      setProducts(prods.items);setTotal(prods.total);setLoadedKey(queryKey)
      const lastPage=Math.max(1,Math.ceil(prods.total/pageSize))
      if(page>lastPage)setQuery('page',lastPage)
    } catch (err) {
      if (sequence === loadSequence.current){setError(err.message);setFailedKey(queryKey)}
    }finally{if(sequence===loadSequence.current)setLoading(false)}
  }, [filter, subcategory, feature, search, inventory,sort,page,pageSize])

  useEffect(() => {
    const timer = setTimeout(load, search ? 350 : 0)
    return () => { clearTimeout(timer); loadSequence.current += 1 }
  }, [load, search])

  useEffect(() => {
    setSelected(new Set())
  }, [filter, subcategory, feature, search, inventory, sort, pageSize, page])

  const updateStock = (product, delta) => {
    // Кожен товар має власну Promise-чергу. Серверний delta атомарний, а
    // черга гарантує порядок відповідей: без неї два швидкі "+" могли
    // завершитись n+2, а потім запізніла відповідь n+1 відмалювала старий
    // залишок, хоча в БД уже все правильно.
    const previous = stockQueueRef.current.get(product.id) || Promise.resolve()
    const current = previous.catch(() => null).then(async () => {
      try {
        const updated = await api.products.adjustStock(product.id, delta)
        setProducts((list) => list.map((p) => (p.id === updated.id ? updated : p)))
        if(inventory)await load()
      } catch (err) {
        notify(err.message, 'bad')
        await load()
      }
    })
    stockQueueRef.current.set(product.id, current)
    current.finally(() => {
      if (stockQueueRef.current.get(product.id) === current) stockQueueRef.current.delete(product.id)
    })
    return current
  }

  const purgeProduct = async (product) => {
    if (!confirmPurge(product.name)) return
    try {
      await api.products.purge(product.id)
      notify('Товар стерто назавжди')
      setSelected((current) => {
        const next = new Set(current)
        next.delete(product.id)
        return next
      })
      load()
    } catch (err) {
      notify(err.message, 'bad')
    }
  }

  const hide = async (product) => {
    if (!confirm(`Прибрати «${product.name}» з каталогу? Історія замовлень збережеться.`)) return
    try {
      await api.products.remove(product.id)
      notify('Товар прибрано з каталогу')
      setSelected((current) => {
        const next = new Set(current)
        next.delete(product.id)
        return next
      })
      load()
    } catch (err) {
      notify(err.message, 'bad')
    }
  }

  const show = async (product) => {
    try {
      const updated = await api.products.patch(product.id, { is_active: true })
      setProducts((list) => list.map((p) => (p.id === updated.id ? updated : p)))
      if(inventory)await load()
      notify('Товар повернуто в каталог')
    } catch (err) {
      notify(err.message, 'bad')
    }
  }

  const pageCount = Math.max(1, Math.ceil((total || 0) / pageSize))
  const safePage = page
  const visibleProducts = currentProducts || []
  const visibleIds = visibleProducts.map((p) => p.id)
  // Перший товар кожної категорії на цій сторінці → заголовок групи перед ним.
  const groupStarts = new Map(sort === 'category-asc'
    ? groupConsecutive(visibleProducts, (p) => p.category_name || '', (key) => key || 'Без категорії').map((group) => [group.items[0].id, group])
    : [])
  const allVisibleSelected = visibleIds.length > 0 && visibleIds.every((id) => selected.has(id))


  const toggleSelected = (id) => {
    setSelected((current) => {
      const next = new Set(current)
      if (next.has(id)) next.delete(id)
      else next.add(id)
      return next
    })
  }

  const toggleVisible = () => {
    setSelected((current) => {
      const next = new Set(current)
      const select = !visibleIds.every((id) => next.has(id))
      visibleIds.forEach((id) => (select ? next.add(id) : next.delete(id)))
      return next
    })
  }

  const runBulk = async () => {
    if (!bulkAction || selected.size === 0 || bulkBusy) return
    const chosen = (products || []).filter((p) => selected.has(p.id))
    if (chosen.length === 0) return

    if (bulkAction === 'hide' && !confirm(
      `Прибрати з каталогу вибрані товари (${chosen.length} шт)? Історія замовлень збережеться.`,
    )) return

    setBulkBusy(true)
    try {
      const targets = chosen.filter((p) => bulkAction === 'hide' ? p.is_active : !p.is_active)
      const results = await Promise.allSettled(targets.map((p) => api.products.patch(p.id, { is_active: bulkAction === 'show' })))
      const failed = results.filter((r) => r.status === 'rejected')
      notify(`Оновлено: ${results.length - failed.length}${failed.length ? ` · Помилки: ${failed.length}` : ''}`, failed.length ? 'bad' : 'ok')
      setSelected(new Set())
      setBulkAction('')
      await load()
    } catch (err) {
      notify(err.message, 'bad')
    } finally {
      setBulkBusy(false)
    }
  }

  return (
    <>
      <div className="page-head catalog-page-head">
        <div>
          <h1>Каталог</h1>
          <p>Єдиний каталог бота, Mini App і сайту: ціни, залишки, публікація й SEO <HelpLink topic="catalog" /></p>
        </div>
        <div className="catalog-head-actions">
          <button className="btn ghost" onClick={() => api.products.exportXlsx().catch(e => notify(e.message, 'bad'))}>Експорт XLSX</button>
          <button className="btn ghost" onClick={() => setImporting(true)}>Імпорт XLSX</button>
          <button
            className="btn ghost catalog-categories-btn"
            onClick={() => setManagingCategories(true)}
            title="Керувати категоріями"
          >
            <span className="catalog-categories-wide">Категорії</span>
            <span className="catalog-categories-short" aria-hidden="true">▦</span>
          </button>
          <button className="btn catalog-add-btn" onClick={() => setEditing({})}>
            <span aria-hidden="true">＋</span>
            <span className="catalog-add-wide">Додати товар</span>
            <span className="catalog-add-short">Додати</span>
          </button>
        </div>
      </div>

      <div className="catalog-toolbar">
        <label className="catalog-filter">
          <span>Категорія</span>
          <select className="input" value={filter} onChange={(e) => setFilter(e.target.value)}>
            <option value="">Усі категорії</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>{c.name} ({c.products_count})</option>
            ))}
          </select>
        </label>

        <label className="catalog-filter">
          <span>Пошук</span>
          <div className="catalog-search-box">
            <span className="catalog-search-icon" aria-hidden="true">⌕</span>
            <input
              className="input"
              maxLength={160} placeholder="Назва або SKU…"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </div>
        </label>

        <div className="catalog-toolbar-meta">
          <span className="catalog-found">
            Знайдено товарів: <strong>{currentProducts?total:'—'}</strong>
          </span>
          <label className="catalog-sort">
            <span className="catalog-sort-title">Сортування</span>
            <select className="input" value={sort} onChange={(e) => setSort(e.target.value)}>
              {SORT_OPTIONS.map(([value, label]) => (
                <option key={value} value={value}>{label}</option>
              ))}
            </select>
          </label>
        </div>
      </div>

      {skuReport?.count > 0 && <div className="catalog-attention" role="status"><span><strong>Артикули не за стандартом: {skuReport.count}</strong> — формат ELF-ГГГГ-НННННН-К. Старі артикули після виправлення залишаються псевдонімами.</span><button className="btn small" onClick={() => setSkuOpen(true)}>Переглянути</button></div>}
      {attention > 0 && inventory !== 'attention' && <div className="catalog-attention" role="status"><span><strong>Потребують уваги: {attention}</strong> — активні товари без фото, опису чи категорії. Вони є в боті й Mini App, але не показуються на сайті.</span><button className="btn small" onClick={() => setQuery('inventory', 'attention')}>Показати</button></div>}
      <div className="catalog-extra-filters"><label><span>Стан товарів</span><select className="input" aria-label="Стан товарів" value={inventory} onChange={event=>setQuery('inventory',event.target.value)}><option value="">Усі стани</option>{INVENTORY.map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
        <label><span>Субкатегорія</span><select className="input" aria-label="Фільтр субкатегорії" value={subcategory} onChange={(e) => setQuery('subcategory', e.target.value)}><option value="">Усі субкатегорії</option>{subcategories.map((s) => <option key={s.id} value={s.id}>{s.name}{s.category_name ? ` · ${s.category_name}` : ''}</option>)}</select></label>
        <label><span>Відображення</span><select className="input" aria-label="Фільтр відображення" value={feature} onChange={(e) => setQuery('feature', e.target.value)}><option value="">Усі товари</option><option value="new">Новинки</option><option value="sale">Акції</option><option value="ungrouped">Без категорій і субкатегорій</option></select></label>
      </div>
      {(category || subcategory || inventory || feature || search || sort!=='name-asc') && <button className="btn ghost small" onClick={resetFilters}>Скинути всі фільтри</button>}
      <ErrorBar error={currentError}/>{currentError && <div className="commerce-actions"><span className="faint">{currentProducts?'Показані попередні дані.':'Каталог не завантажено.'}</span><button className="btn ghost small" disabled={loading} onClick={load}>Повторити</button></div>}{loading && currentProducts && <p className="faint" role="status">Оновлюємо товари…</p>}

      {!currentProducts ? (
        currentError?null:<Loading />
      ) : currentProducts.length === 0 ? (
        (category || subcategory || feature || inventory || search) ? (
          <Empty title="Нічого не знайдено">
            За цим відбором товарів немає. Можливо, вони в іншій категорії.
            <div className="u-mt-3">
              <button className="btn ghost small" onClick={resetFilters}>
                Показати всі товари
              </button>
            </div>
          </Empty>
        ) : (
          <Empty title="Товарів немає">
            Додайте товар, ціну, залишок і зображення, щоб опублікувати його на вітрині.
          </Empty>
        )
      ) : (
        <section className="catalog-panel" aria-label="Список товарів">
          <div className="catalog-list-head">
            <label className="catalog-check">
              <input
                type="checkbox"
                checked={allVisibleSelected}
                onChange={toggleVisible}
                aria-label="Вибрати товари на цій сторінці"
              />
            </label>
            <span>Товар</span>
            <span>Категорія</span>
            <span>Ціна</span>
            <span>Залишок</span>
            <span>Статус</span>
            <span>Дії</span>
          </div>

          <div className="catalog-list">
            {visibleProducts.map((p) => (
              <Fragment key={p.id}>
              {groupStarts.has(p.id) && (
                <h2 className="catalog-group-head">
                  <span>{groupStarts.get(p.id).label}</span>
                  <span className="faint">{groupStarts.get(p.id).items.length} {plural(groupStarts.get(p.id).items.length, ['товар', 'товари', 'товарів'])} на сторінці</span>
                </h2>
              )}
              <article className="catalog-product">
                <label className="catalog-check catalog-row-check">
                  <input
                    type="checkbox"
                    checked={selected.has(p.id)}
                    onChange={() => toggleSelected(p.id)}
                    aria-label={`Вибрати ${p.name}`}
                  />
                </label>

                <div className="catalog-product-main">
                  <ProductThumb product={p} />
                  <div className="catalog-product-copy">
                    <Link className="catalog-product-link" to={`/catalog/products/${p.id}`} state={{ catalogBack }}><strong title={p.name}>{p.name}</strong></Link>
                    <span className="mono muted" style={{fontSize: 12}}>{p.sku}</span>
                    {p.description && <p>{p.description}</p>}
                    <span className="catalog-mobile-category">{[p.category_name, p.subcategory_name].filter(Boolean).join(" / ") || "Без груп"}</span>
                  </div>
                </div>

                <div className="catalog-category muted">{[p.category_name, p.subcategory_name].filter(Boolean).join(" / ") || "Без груп"}</div>

                <div className="catalog-price">
                  <strong>{money(p.price)}</strong>
                  {p.is_sale && p.old_price && <s>{money(p.old_price)}</s>}
                </div>

                <div className="catalog-stock" aria-label={`Залишок ${p.stock}`}>
                  <button
                    className="catalog-stepper"
                    onClick={() => updateStock(p, -1)}
                    disabled={p.stock <= 0}
                    aria-label={`Зменшити залишок ${p.name}`}
                  >
                    −
                  </button>
                  <span className="mono">{p.stock}</span>
                  <button
                    className="catalog-stepper"
                    onClick={() => updateStock(p, 1)}
                    aria-label={`Збільшити залишок ${p.name}`}
                  >
                    +
                  </button>
                </div>

                <div className="catalog-status-cell">
                  <ProductStatus product={p} /><div className="catalog-flags">{p.is_active && p.site_issues?.length > 0 && <span className="chip warn" title={'Не на сайті: ' + p.site_issues.map((k) => SITE_ISSUES[k] || k).join('; ')}>Потребує уваги</span>}{p.is_new && <span className="chip ok">Новинка</span>}{p.is_sale && <span className="chip">Акція</span>}</div>
                </div>

                <div className="catalog-actions">
                  <Link className="btn small catalog-edit" to={`/catalog/products/${p.id}`} state={{ catalogBack }}>
                    <span aria-hidden="true">✎</span> Відкрити
                  </Link>
                  {p.is_active ? (
                    <button
                      className="btn ghost small catalog-visibility"
                      onClick={() => hide(p)}
                      title="Зникне з бота, лишиться в історії"
                    >
                      Прибрати
                    </button>
                  ) : (
                    <button
                      className="btn ghost small catalog-visibility"
                      onClick={() => show(p)}
                    >
                      Показати
                    </button>
                  )}
                  {/* Стерти назавжди — лише адміністратор; менеджер приховує. */}
                  {isAdmin() && (
                    <button
                      className="btn danger small"
                      onClick={() => purgeProduct(p)}
                      title="Стерти з бази назавжди. Необоротно"
                    >
                      Стерти
                    </button>
                  )}
                </div>
              </article>
              </Fragment>
            ))}
          </div>

          <footer className="catalog-footer">
            {/* UI-010: групові дії з'являються лише після вибору й прямо
                кажуть, що стосуються тільки цієї сторінки: вибір скидається
                при зміні сторінки або фільтра. */}
            {selected.size === 0 ? <div className="catalog-bulk faint">Позначте товари, щоб приховати або показати їх разом.</div>
              : <div className="catalog-bulk has-selection" role="region" aria-label="Дії з вибраними товарами">
              <span role="status">Вибрано <strong>{selected.size}</strong> з {visibleIds.length} на цій сторінці</span>
              <select
                className="input"
                aria-label="Дія з вибраними"
                value={bulkAction}
                onChange={(e) => setBulkAction(e.target.value)}
              >
                <option value="">Дія з вибраними</option>
                <option value="hide">Прибрати з каталогу</option>
                <option value="show">Показати в каталозі</option>
              </select>
              <button
                className="btn ghost small"
                disabled={!bulkAction || bulkBusy}
                onClick={runBulk}
              >
                {bulkBusy ? 'Виконую…' : 'Застосувати'}
              </button>
              <button type="button" className="btn ghost small" disabled={bulkBusy} onClick={() => { setSelected(new Set()); setBulkAction('') }}>
                Зняти вибір
              </button>
            </div>}

            <div className="catalog-pagination">
              <label>
                <span>Показати:</span>
                <select
                  className="input"
                  value={pageSize}
                  onChange={(e) => setPageSize(Number(e.target.value))}
                >
                  <option value={10}>10</option>
                  <option value={20}>20</option>
                  <option value={50}>50</option>
                </select>
              </label>
              <button
                className="catalog-page-btn"
                disabled={safePage <= 1 || loading}
                onClick={() => setPage((value) => Math.max(1, value - 1))}
                aria-label="Попередня сторінка"
              >
                ‹
              </button>
              {paginationNumbers(safePage, pageCount).map((number) => (
                <button
                  key={number}
                  className={`catalog-page-btn ${safePage === number ? 'active' : ''}`}
                  onClick={() => setPage(number)}
                >
                  {number}
                </button>
              ))}
              {pageCount > 3 && <span className="catalog-page-more">…</span>}
              <button
                className="catalog-page-btn"
                disabled={safePage >= pageCount || loading}
                onClick={() => setPage((value) => Math.min(pageCount, value + 1))}
                aria-label="Наступна сторінка"
              >
                ›
              </button>
              <span className="catalog-total">з {total} товарів</span>
            </div>
          </footer>
        </section>
      )}

      {skuOpen && skuReport && <SkuAuditModal report={skuReport} onClose={() => setSkuOpen(false)} onFixed={() => { setSkuOpen(false); loadSku(); load() }} />}
      {importing && <ImportProductsModal onClose={() => setImporting(false)} onDone={load} />}

      {editing && <NewProductModal categories={categories} subcategories={subcategories} onClose={() => setEditing(null)} onSaved={(product) => navigate(`/catalog/products/${product.id}`, { state: { catalogBack } })} />}
      {managingCategories && <TaxonomyManager categories={categories} subcategories={subcategories} onClose={() => setManagingCategories(false)} onChanged={load} />}

    </>
  )
}
