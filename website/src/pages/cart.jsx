import ShippingOffers from '../ShippingOffers'
import { Suspense, lazy, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useRoute, usePageMeta } from '../router.jsx'
import {
  ApiError, accountStore, api, cartStore, clearCart, productPath, removeLine, session, setQty, uah, useCatalog, useConfig, useLoad, useStore, MAX_QTY, date,
} from '../core.js'
import { Breadcrumbs, Empty, ErrorState, Icon, Photo, Qty } from '../ui.jsx'
import { useLeaving } from '../motion.js'
import { cutoffText } from '../schedule.jsx'
import { track, trackFieldErrors } from '../funnel.js'
const AlsoBought = lazy(() => import('../growth.jsx').then((m) => ({ default: m.AlsoBought }), () => ({ default: () => null })))

// ------------------------------------------------------------------ кошик

/** Перевірка цін і залишків на сервері: зміни показуються до оформлення. */
function useCartCheck(cart) {
  const key = cart.map((l) => `${l.product_id}:${l.qty}`).join(',')
  return useLoad(() => cart.length ? api('/api/web/cart/check', { method: 'POST', body: { items: cart.map(({ product_id, qty }) => ({ product_id, qty })) } }) : { items: [] }, [key])
}

/** Комісія накладеного платежу: «2% + 20 грн». Без даних — порожньо, а не «NaN%». */
function codFee(delivery) {
  const pct = Number(delivery?.cod_percent), fixed = Number(delivery?.cod_fixed)
  const parts = []
  if (delivery?.cod_percent != null && delivery.cod_percent !== '' && Number.isFinite(pct)) parts.push(`${pct}%`)
  if (delivery?.cod_fixed != null && delivery.cod_fixed !== '' && Number.isFinite(fixed)) parts.push(`${fixed} грн`)
  return parts.join(' + ')
}

export function Cart() {
  const cart = useStore(cartStore)
  const catalog = useCatalog()
  const check = useCartCheck(cart)
  const config = useConfig()
  const [removing, remove] = useLeaving(removeLine)
  usePageMeta('Кошик')
  const byId = new Map((catalog.data?.products || []).map((p) => [p.id, p]))
  const offers = check.loading ? [] : check.data?.shipping_offers
  const status = new Map((check.data?.items || []).map((l) => [l.product_id, l]))
  const problems = []
  cart.forEach((line) => {
    const s = status.get(line.product_id)
    if (!s) return
    const name = s.name || line.name || 'Позиція'
    if (!s.available) problems.push(`«${name}» зараз недоступна — приберіть її з кошика.`)
    else if (s.stock < line.qty) problems.push(`«${name}»: залишилось ${s.stock} шт.`)
    else if (line.price && s.price && Number(s.price) !== Number(line.price)) problems.push(`«${name}»: ціна змінилася з ${uah(line.price)} на ${uah(s.price)}.`)
  })
  const subtotal = cart.reduce((sum, l) => sum + Number(status.get(l.product_id)?.price ?? byId.get(l.product_id)?.price ?? l.price ?? 0) * l.qty, 0)
  const blocked = cart.some((l) => { const s = status.get(l.product_id); return s && (!s.available || s.stock < l.qty) })
  // Покупець побачив нову ціну — запамʼятовуємо її, щоб попередження не висіло вічно.
  useEffect(() => {
    if (!check.data) return
    const prices = new Map(check.data.items.map((l) => [l.product_id, l.price]))
    if (cart.some((l) => prices.get(l.product_id) && l.price !== prices.get(l.product_id))) {
      const timer = setTimeout(() => cartStore.set((lines) => lines.map((l) => prices.get(l.product_id) ? { ...l, price: prices.get(l.product_id) } : l)), 15000)
      return () => clearTimeout(timer)
    }
  }, [check.data])
  if (!cart.length) return (
    <>
      <Breadcrumbs items={[{ label: 'Кошик' }]} />
      <Empty page icon="bag" title="Кошик порожній" text="У кошику ще немає позицій." action={<Link className="btn" to="/catalog">До каталогу</Link>} />
    </>
  )
  return (
    <>
      <Breadcrumbs items={[{ label: 'Кошик' }]} />
      <h1>Кошик</h1>
      {problems.length > 0 && <div className="notice warn" role="alert"><strong>Кошик змінився</strong><ul>{problems.map((p) => <li key={p}>{p}</li>)}</ul></div>}
      {check.error && <div className="notice warn" role="alert">Не вдалося перевірити наявність: {check.error.message} <button className="link-btn" onClick={check.reload}>Повторити</button></div>}
      <div className="two-col">
        <section className="card" aria-label="Позиції кошика">
          <ul className="lines">
            {cart.map((line, index) => {
              const p = byId.get(line.product_id), s = status.get(line.product_id)
              const unit = s?.price ?? p?.price ?? line.price
              return (
                <li className={`line${removing.has(line.product_id) ? ' leaving' : ''}`} key={line.product_id} style={{ '--i': index }}>
                  <Photo src={p?.photo} alt="" className="thumb" label="" />
                  <div className="line-main">
                    {p ? <Link to={productPath(p)}><strong>{p.name}</strong></Link> : <strong>{line.name || 'Товар'}</strong>}
                    <span className="meta">{[p?.sku, uah(unit) + ' / шт.'].filter(Boolean).join(' · ')}</span>
                    {s && !s.available && <span className="stock out">Недоступно</span>}
                    {s && s.available && s.stock < line.qty && <span className="stock low">Залишилось {s.stock} шт.</span>}
                    <Qty value={line.qty} max={s?.stock || p?.stock || MAX_QTY} label={p?.name || ''} onChange={(q) => setQty(line.product_id, q)} />
                  </div>
                  <div className="line-side">
                    <strong>{uah(Number(unit) * line.qty)}</strong>
                    <button type="button" className="link-btn muted" onClick={() => remove(line.product_id)}>Видалити<span className="sr-only"> {p?.name}</span></button>
                  </div>
                </li>
              )
            })}
          </ul>
          <Link to="/catalog" className="row-link">Продовжити перегляд каталогу <Icon name="chevron" size={16} /></Link>
        </section>
        <aside className="card summary" aria-label="Підсумок">
          <ShippingOffers offers={offers} />
          <h2>Підсумок</h2>
          <dl>
            <div><dt>Товари</dt><dd>{uah(subtotal)}</dd></div>
            <div><dt>Доставка</dt><dd>{offers?.[0]?.earned ? '0 грн' : config.data ? `від ${config.data.delivery.cost_from} грн за тарифами НП` : 'уточнюється'}</dd></div>
            <div><dt>Комісія накладеного платежу</dt><dd>{codFee(config.data?.delivery) || 'за умовами'}</dd></div>
          </dl>
          <p className="total">Разом <strong>{uah(subtotal)}</strong></p>
          <p className="fine">Знижки й бонуси сервер розрахує на кроці оформлення.</p>
          <Link className={`btn primary block ${blocked ? 'disabled' : ''}`} to="/checkout" aria-disabled={blocked || undefined} onClick={(e) => blocked && e.preventDefault()}>Оформити замовлення</Link>
          {blocked && <p className="fine error">Спершу виправте позиції з попередженням.</p>}
        </aside>
      </div>
      <Suspense fallback={null}><AlsoBought ids={cart.map((l) => l.product_id)} title="Додайте до замовлення" exclude={cart.map((l) => l.product_id)} /></Suspense>
    </>
  )
}

// ------------------------------------------------------------------ оформлення

// Чернетка форми у вкладці: переживає оновлення сторінки й перехід на оферту, зникає з вкладкою.
// Галочки згоди не зберігаються: їх покупець ставить свідомо щоразу.
const DRAFT_KEY = 'vapora.checkout-draft'
const DRAFT_FIELDS = ['contact_surname', 'contact_name', 'contact_patronymic', 'contact_phone', 'city', 'address',
  'delivery_method', 'delivery_city_ref', 'delivery_warehouse_ref', 'payment_method', 'comment']
function readDraft() {
  try {
    const raw = JSON.parse(sessionStorage.getItem(DRAFT_KEY) || 'null')
    if (!raw || typeof raw !== 'object') return null
    const form = Object.fromEntries(DRAFT_FIELDS.filter((k) => typeof raw.form?.[k] === 'string').map((k) => [k, raw.form[k]]))
    return { form, promo: typeof raw.promo === 'string' ? raw.promo : '', settlement: typeof raw.settlement === 'string' ? raw.settlement : '' }
  } catch { return null }
}
function writeDraft(form, promo, settlement) {
  try { sessionStorage.setItem(DRAFT_KEY, JSON.stringify({ form: Object.fromEntries(DRAFT_FIELDS.map((k) => [k, form[k]])), promo, settlement })) } catch { /* приватний режим */ }
}
const clearDraft = () => { try { sessionStorage.removeItem(DRAFT_KEY) } catch { /* приватний режим */ } }

/** Вузький екран (≤ 900 px): підсумок переїжджає з бічної колонки у форму, перед кнопкою. */
function useNarrow() {
  const query = '(max-width: 900px)'
  const [narrow, setNarrow] = useState(() => typeof window.matchMedia === 'function' && window.matchMedia(query).matches)
  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return undefined
    const list = window.matchMedia(query)
    const update = () => setNarrow(list.matches)
    list.addEventListener?.('change', update)
    return () => list.removeEventListener?.('change', update)
  }, [])
  return narrow
}

/** Клавіатура для списку підказок: стрілки, Enter — вибір, Esc — закрити. */
function useListKeys(items, open, setOpen, pick) {
  const [active, setActive] = useState(-1)
  useEffect(() => { setActive(-1) }, [items, open])
  function onKeyDown(event) {
    if (event.key === 'ArrowDown' || event.key === 'ArrowUp') {
      if (!items.length) return
      event.preventDefault()
      setOpen(true)
      const step = event.key === 'ArrowDown' ? 1 : -1
      setActive((i) => (i + step + items.length) % items.length)
    } else if (event.key === 'Enter' && open && active >= 0 && items[active]) {
      event.preventDefault()
      pick(items[active])
    } else if (event.key === 'Escape' && open) {
      event.preventDefault()
      setOpen(false)
    }
  }
  return { active, onKeyDown }
}

function newKey() {
  const bytes = new Uint8Array(16)
  crypto.getRandomValues(bytes)
  return 'web-' + [...bytes].map((b) => b.toString(16).padStart(2, '0')).join('')
}

/** Підказки довідника Нової пошти; збій або відсутній ключ — ручне введення. */
function useDirectory(path, params, enabled) {
  const [state, setState] = useState({ items: [], manual: false, loading: false })
  const key = JSON.stringify(params)
  useEffect(() => {
    if (!enabled) { setState({ items: [], manual: false, loading: false }); return }
    const controller = new AbortController()
    setState({ items: [], manual: false, loading: true })
    const timer = setTimeout(() => {
      api(`${path}?${new URLSearchParams(params)}`, { signal: controller.signal })
        .then((data) => !controller.signal.aborted && setState({ items: data.items || [], manual: Boolean(data.manual), loading: false }))
        .catch(() => !controller.signal.aborted && setState({ items: [], manual: true, loading: false }))
    }, 250)
    return () => { clearTimeout(timer); controller.abort() }
  }, [key, enabled])
  return state
}

const PHONE = /^(\+?38)?0\d{9}$/
function validate(form, delivery) {
  const errors = {}
  if (!form.contact_surname.trim()) errors.contact_surname = 'Вкажіть прізвище'
  if (!form.contact_name.trim()) errors.contact_name = 'Вкажіть імʼя'
  if (!PHONE.test(form.contact_phone.replace(/[\s()-]/g, ''))) errors.contact_phone = 'Номер у форматі 0XX XXX XX XX'
  if (!form.city.trim()) errors.city = 'Вкажіть населений пункт'
  if (!form.address.trim()) errors.address = form.delivery_method === 'courier' ? 'Вкажіть адресу доставки' : 'Оберіть відділення або поштомат'
  if (!form.age_confirmed) errors.age_confirmed = 'Підтвердьте вік'
  if (form.delivery_method === 'courier' && !delivery?.courier_enabled) errors.address = 'Курʼєрська доставка недоступна'
  return errors
}

function Field({ id, label, error, hint, children }) {
  return (
    <div className={`field ${error ? 'invalid' : ''}`}>
      <label htmlFor={id}>{label}</label>
      {children}
      {hint && !error && <span className="hint" id={id + '-hint'}>{hint}</span>}
      {error && <span className="error" id={id + '-error'} role="alert">{error}</span>}
    </div>
  )
}

const EMPTY = { contact_surname: '', contact_name: '', contact_patronymic: '', contact_phone: '', city: '', address: '',
  delivery_method: 'warehouse', delivery_city_ref: '', delivery_warehouse_ref: '', payment_method: 'cod', comment: '',
  promo_code: '', age_confirmed: false }

export function Checkout() {
  const cart = useStore(cartStore)
  const config = useConfig()
  const { go } = useRoute()
  const [draft] = useState(readDraft)
  const [form, setForm] = useState(() => ({ ...EMPTY, ...draft?.form }))
  const [errors, setErrors] = useState({})
  const [quote, setQuote] = useState(null)
  const [quoteError, setQuoteError] = useState(null)
  const [sending, setSending] = useState(false)
  const [failure, setFailure] = useState('')
  const [promo, setPromo] = useState(draft?.promo || '')
  const [promoOpen, setPromoOpen] = useState(Boolean(draft?.promo))
  const [citySettlement, setCitySettlement] = useState(draft?.settlement || '')
  const [cityOpen, setCityOpen] = useState(false)
  const [whOpen, setWhOpen] = useState(false)
  // Обране відділення з довідника: тип (поштомат) і CityRef для розрахунку доставки.
  const [pickedWh, setPickedWh] = useState(null)
  const [shipping, setShipping] = useState(null)
  const keyRef = useRef(sessionStorage.getItem('vapora.checkout-key') || newKey())
  const delivery = config.data?.delivery
  const { data: defaults } = useLoad(async () => {
    await session()
    return accountStore.get().has_session ? api('/api/web/checkout/defaults') : null
  })
  // Поля з чернетки — уже вибір покупця: пізні дані з кабінету їх не перезаписують.
  const edited = useRef(new Set(Object.keys(draft?.form || {}).filter((k) => draft.form[k])))
  const narrow = useNarrow()
  const request = useRef(0)
  usePageMeta('Оформлення замовлення')
  useEffect(() => { if (cart.length) track('begin_checkout') }, [cart.length > 0])
  const items = useMemo(() => cart.map(({ product_id, qty }) => ({ product_id, qty })), [cart])
  const set = (name, value) => { edited.current.add(name); setForm((f) => ({ ...f, [name]: value })); setErrors((e) => ({ ...e, [name]: undefined })) }

  async function requote(code = promo) {
    const id = ++request.current
    setQuote(null)
    setQuoteError(null)
    try {
      await session()
      if (id !== request.current) return
      const result = await api('/api/web/checkout/quote', { method: 'POST', body: { items, promo_code: code || null } })
      if (id === request.current) {
        // A successful first quote creates a guest session on the server.
        const account = accountStore.get()
        if (!account.has_session) accountStore.set({ ...account, has_session: true })
        setQuote({ ...result, appliedCode: code })
      }
    } catch (error) {
      if (id === request.current) setQuoteError(error)
    }
  }
  useEffect(() => { if (items.length) requote() }, [JSON.stringify(items)])
  useEffect(() => { sessionStorage.setItem('vapora.checkout-key', keyRef.current) }, [])
  useEffect(() => { writeDraft(form, promo, citySettlement) }, [form, promo, citySettlement])
  // The destination is one unit. Late defaults must never complete a different city.
  useEffect(() => {
    if (!delivery || !defaults) return
    setForm(f => {
      const next = { ...f }
      for (const key of ['contact_name', 'contact_surname', 'contact_patronymic', 'contact_phone']) {
        if (!edited.current.has(key) && defaults[key]) next[key] = defaults[key]
      }
      const destination = ['city', 'address', 'delivery_method', 'delivery_city_ref', 'delivery_warehouse_ref']
      const method = defaults.delivery_method || 'warehouse'
      if (defaults.city && !destination.some(key => edited.current.has(key)) &&
          (method === 'warehouse' || (method === 'courier' && delivery.courier_enabled))) {
        next.city = defaults.city
        next.address = defaults.address || ''
        next.delivery_method = method
        next.delivery_city_ref = defaults.delivery_city_ref || ''
        next.delivery_warehouse_ref = method === 'warehouse' && defaults.delivery_city_ref ? defaults.delivery_warehouse_ref || '' : ''
      }
      return next
    })
  }, [delivery, defaults])

  const cities = useDirectory('/api/web/delivery/cities', { q: form.city }, cityOpen && form.city.trim().length >= 2 && delivery?.novaposhta_enabled)
  const warehouses = useDirectory('/api/web/delivery/warehouses', { city_ref: form.delivery_city_ref, settlement_ref: citySettlement, q: form.delivery_warehouse_ref ? '' : form.address },
    whOpen && form.delivery_method === 'warehouse' && Boolean(form.delivery_city_ref || citySettlement) && delivery?.novaposhta_enabled)

  function pickCity(c) {
    set('city', c.label || c.name); set('delivery_city_ref', c.ref || ''); setCitySettlement(c.settlement_ref || '')
    set('address', ''); set('delivery_warehouse_ref', ''); setCityOpen(false)
  }
  function pickWarehouse(w) {
    set('address', w.label); set('delivery_warehouse_ref', w.city_ref || form.delivery_city_ref ? w.ref : '')
    if (w.city_ref && !form.delivery_city_ref) set('delivery_city_ref', w.city_ref)
    setPickedWh(w)
    setWhOpen(false)
  }
  // Попередній розрахунок доставки тим самим серверним кодом, що й у Mini App.
  // Платять його перевізникові, тож у суму замовлення він не входить.
  const priceCityRef = (pickedWh && pickedWh.ref === form.delivery_warehouse_ref && pickedWh.city_ref) || form.delivery_city_ref
  useEffect(() => {
    if (!priceCityRef || !items.length || !delivery?.novaposhta_enabled) { setShipping(null); return undefined }
    let alive = true
    const timer = setTimeout(() => {
      api('/api/web/delivery/price', { method: 'POST', body: { items, city_ref: priceCityRef, settlement_ref: citySettlement,
        method: form.delivery_method, payment_method: form.payment_method } })
        .then((data) => alive && setShipping(data))
        .catch(() => alive && setShipping(null))
    }, 300)
    return () => { alive = false; clearTimeout(timer) }
  }, [priceCityRef, citySettlement, form.delivery_method, form.payment_method, JSON.stringify(items), delivery?.novaposhta_enabled])
  // Післяплату в поштоматі можна лише онлайн до відкриття комірки — кажемо про це до замовлення, а не біля поштомата.
  const postomatCod = form.delivery_method === 'warehouse' && form.payment_method === 'cod' &&
    (Boolean(pickedWh?.is_postomat && pickedWh.ref === form.delivery_warehouse_ref) || /поштомат/i.test(form.address))
  const cityKeys = useListKeys(cities.items, cityOpen, setCityOpen, pickCity)
  const whKeys = useListKeys(warehouses.items, whOpen, setWhOpen, pickWarehouse)
  // Телефон перевіряємо, щойно покупець вийшов з поля, а не лише на «Підтвердити».
  function checkPhone() {
    const value = form.contact_phone.replace(/[\s()-]/g, '')
    if (value && !PHONE.test(value)) {
      setErrors((e) => ({ ...e, contact_phone: 'Номер у форматі 0XX XXX XX XX' }))
      trackFieldErrors(['contact_phone'])
    }
  }

  async function submit(event) {
    event.preventDefault()
    const found = validate(form, delivery)
    setErrors(found)
    if (Object.keys(found).length) {
      trackFieldErrors(Object.keys(found))
      document.getElementById(Object.keys(found)[0])?.focus()
      return
    }
    if (!quote || promo !== quote.appliedCode) { await requote(); return }
    setSending(true); setFailure('')
    // Згода з офертою — текстом над кнопкою, як у Mini App: натискання «Підтвердити» і є згодою.
    const body = { ...form, terms_accepted: true, contact_patronymic: form.contact_patronymic || null, comment: form.comment || null,
      promo_code: promo || null, delivery_city_ref: form.delivery_city_ref || null,
      delivery_warehouse_ref: form.delivery_method === 'warehouse' ? form.delivery_warehouse_ref || null : null,
      checkout_key: keyRef.current, quote_token: quote.quote_token,
      attribution: { source: 'elfar_website', medium: 'website' } }
    try {
      const order = await api('/api/web/checkout', { method: 'POST', body })
      track('purchase')
      clearCart()
      clearDraft()
      sessionStorage.removeItem('vapora.checkout-key')
      go(`/order/${order.order_id}?new=1`)
    } catch (error) {
      if (error.status === 409) {
        // Ціна, наявність чи знижка змінилися: показуємо новий розрахунок.
        setFailure(`${error.message}. Перевірте оновлений підсумок і підтвердіть ще раз.`)
        await requote()
      } else if (error.status === 0) {
        // Звʼязок обірвався: замовлення могло створитися. Ключ той самий — повтор не задублює.
        try {
          const status = await api(`/api/web/checkout/status?checkout_key=${keyRef.current}`)
          if (status.found) {
            track('purchase')
            sessionStorage.removeItem('vapora.checkout-key')
            clearDraft()
            clearCart()
            go(`/order/${status.order_id}?new=1`)
            return
          }
        } catch { /* лишаємо повідомлення нижче */ }
        setFailure(error.message)
      } else setFailure(error.message)
    } finally { setSending(false) }
  }

  if (!cart.length) return (
    <>
      <Breadcrumbs items={[{ label: 'Кошик', to: '/cart' }, { label: 'Оформлення' }]} />
      <Empty page icon="bag" title="Кошик порожній" text="Додайте товари, щоб оформити замовлення." action={<Link className="btn" to="/catalog">До каталогу</Link>} />
    </>
  )
  const err = (name) => errors[name] ? { 'aria-invalid': true, 'aria-describedby': name + '-error' } : {}
  // Підсумок і промокод — одним екземпляром: у бічній колонці на ПК або у формі перед кнопкою на телефоні,
  // щоб покупець бачив склад, знижку й суму до того, як натисне «Підтвердити».
  const summary = quoteError ? <div className="notice warn" role="alert">{quoteError.message} <Link to="/cart">Перевірити кошик</Link></div> : !quote ? <div aria-busy="true"><div className="sk line" /><div className="sk line short" /></div> : (
    <>
      <ShippingOffers offers={quote.shipping_offers} />
      <ul className="mini-lines">{quote.items.map((l) => <li key={l.product_id}><span>{l.name} × {l.qty}</span><span>{uah(l.line_total)}</span></li>)}</ul>
      <dl>
        <div><dt>Товари</dt><dd>{uah(quote.subtotal)}</dd></div>
        {Number(quote.discount) > 0 && <div><dt>Знижка</dt><dd>−{uah(quote.discount)}</dd></div>}
        <div><dt>Доставка</dt><dd>{quote.shipping_offers?.[0]?.earned ? '0 грн' : shipping?.cost ? `≈ ${uah(shipping.cost)}` : shipping?.cost_from > 0 ? `від ${uah(shipping.cost_from)}` : 'за тарифами НП'}</dd></div>
        {!quote.shipping_offers?.[0]?.earned && shipping?.redelivery > 0 && <div><dt>Комісія за післяплату</dt><dd>≈ {uah(shipping.redelivery)}</dd></div>}
      </dl>
      <p className="total">Разом <strong>{uah(quote.total)}</strong></p>
      {!quote.shipping_offers?.[0]?.earned && shipping && (shipping.cost || shipping.cost_from > 0) && (
        <p className="fine shipping-note">{shipping.source === 'novaposhta' ? `Попередній розрахунок Нової пошти за вагою ${String(shipping.weight).replace('.', ',')} кг.` : 'Приблизна вартість.'} Доставку оплачуєте перевізнику окремо, у суму вона не входить.</p>
      )}
    </>
  )
  // Відкрите поле промокоду відправляє частину покупців шукати код — тож спершу лише посилання.
  const applyPromo = () => requote(promo)
  const promoBlock = !promoOpen ? (
    <button type="button" className="link-btn promo-toggle" onClick={() => { setPromoOpen(true); setTimeout(() => document.getElementById('promo')?.focus(), 0) }}>Маю промокод</button>
  ) : (
    <div className="promo">
      <label htmlFor="promo">Промокод</label>
      <div className="range">
        <input id="promo" value={promo} onChange={(e) => setPromo(e.target.value.toUpperCase())} maxLength={64} autoComplete="off"
          onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); applyPromo() } }} />
        <button className="btn small" type="button" onClick={applyPromo} disabled={sending || (!quote && !quoteError)}>Застосувати</button>
      </div>
    </div>
  )
  return (
    <>
      <Breadcrumbs items={[{ label: 'Кошик', to: '/cart' }, { label: 'Оформлення' }]} />
      <h1>Оформлення замовлення</h1>
      <div className={narrow ? 'checkout-narrow' : 'two-col'}>
        <form className="card form checkout-form" onSubmit={submit} noValidate aria-describedby={failure ? 'checkout-failure' : undefined}>
          <fieldset id="contacts">
            <legend>Контактні дані</legend>
            <div className="field-row">
              <Field id="contact_surname" label="Прізвище" error={errors.contact_surname}><input id="contact_surname" autoComplete="family-name" value={form.contact_surname} onChange={(e) => set('contact_surname', e.target.value)} {...err('contact_surname')} /></Field>
              <Field id="contact_name" label="Імʼя" error={errors.contact_name}><input id="contact_name" autoComplete="given-name" value={form.contact_name} onChange={(e) => set('contact_name', e.target.value)} {...err('contact_name')} /></Field>
            </div>
            <div className="field-row">
              <Field id="contact_patronymic" label="По батькові (необовʼязково)"><input id="contact_patronymic" autoComplete="additional-name" value={form.contact_patronymic} onChange={(e) => set('contact_patronymic', e.target.value)} /></Field>
              <Field id="contact_phone" label="Телефон" error={errors.contact_phone} hint="Для SMS про відправлення й дзвінка менеджера"><input id="contact_phone" type="tel" inputMode="tel" autoComplete="tel" placeholder="067 123 45 67" value={form.contact_phone} onChange={(e) => set('contact_phone', e.target.value)} onBlur={checkPhone} {...err('contact_phone')} /></Field>
            </div>
          </fieldset>
          <fieldset id="delivery">
            <legend>Отримання</legend>
            {delivery?.courier_enabled && (
              <div className="segmented" role="radiogroup" aria-label="Спосіб отримання">
                {[['warehouse', 'Відділення або поштомат'], ['courier', 'Курʼєр Нової пошти']].map(([v, l]) => (
                  <label key={v} className={form.delivery_method === v ? 'on' : ''}><input type="radio" name="delivery_method" value={v} checked={form.delivery_method === v} onChange={() => { set('delivery_method', v); set('address', ''); set('delivery_warehouse_ref', '') }} /> {l}</label>
                ))}
              </div>
            )}
            <Field id="city" label="Населений пункт" error={errors.city} hint={cities.manual ? 'Довідник недоступний — введіть вручну' : undefined}>
              <div className="combo">
                <input id="city" autoComplete="off" value={form.city} role="combobox" aria-expanded={cityOpen && cities.items.length > 0} aria-controls="city-list" aria-autocomplete="list"
                  aria-activedescendant={cityOpen && cityKeys.active >= 0 ? `city-opt-${cityKeys.active}` : undefined} onKeyDown={cityKeys.onKeyDown}
                  onChange={(e) => { set('city', e.target.value); set('delivery_city_ref', ''); setCitySettlement('')
                    if (form.delivery_warehouse_ref) set('address', '')
                    set('delivery_warehouse_ref', '')
                    setCityOpen(true) }}
                  onFocus={() => setCityOpen(true)} onBlur={() => setTimeout(() => setCityOpen(false), 150)} {...err('city')} />
                {cityOpen && cities.items.length > 0 && (
                  <ul id="city-list" role="listbox" className="options">
                    {cities.items.map((c, i) => <li key={(c.ref || '') + (c.settlement_ref || '')} id={`city-opt-${i}`} role="option" className={cityKeys.active === i ? 'active' : undefined} aria-selected={cityKeys.active === i || (cityKeys.active < 0 && Boolean(c.ref) && form.delivery_city_ref === c.ref)} onMouseDown={(e) => { e.preventDefault(); pickCity(c) }}>{c.label || c.name}</li>)}
                  </ul>
                )}
              </div>
            </Field>
            {form.delivery_method === 'warehouse' ? (
              <Field id="address" label="Відділення або поштомат" error={errors.address} hint={!form.delivery_city_ref && !citySettlement && delivery?.novaposhta_enabled ? 'Спершу оберіть населений пункт зі списку' : warehouses.manual ? 'Довідник недоступний — введіть номер і адресу' : undefined}>
                <div className="combo">
                  <input id="address" autoComplete="off" value={form.address} role="combobox" aria-expanded={whOpen && warehouses.items.length > 0} aria-controls="wh-list" aria-autocomplete="list" placeholder="Номер або адреса"
                    aria-activedescendant={whOpen && whKeys.active >= 0 ? `wh-opt-${whKeys.active}` : undefined} onKeyDown={whKeys.onKeyDown}
                    onChange={(e) => { set('address', e.target.value); set('delivery_warehouse_ref', ''); setWhOpen(true) }}
                    onFocus={() => setWhOpen(true)} onBlur={() => setTimeout(() => setWhOpen(false), 150)} {...err('address')} />
                  {whOpen && warehouses.items.length > 0 && (
                    <ul id="wh-list" role="listbox" className="options">
                      {warehouses.items.map((w, i) => <li key={w.ref} id={`wh-opt-${i}`} role="option" className={whKeys.active === i ? 'active' : undefined} aria-selected={whKeys.active === i || (whKeys.active < 0 && form.delivery_warehouse_ref === w.ref)} onMouseDown={(e) => { e.preventDefault(); pickWarehouse(w) }}>{w.label}</li>)}
                    </ul>
                  )}
                </div>
              </Field>
            ) : (
              <Field id="address" label="Адреса доставки" error={errors.address}><input id="address" autoComplete="street-address" value={form.address} onChange={(e) => set('address', e.target.value)} placeholder="Вулиця, будинок, квартира" {...err('address')} /></Field>
            )}
          </fieldset>
          <fieldset id="payment">
            <legend>Оплата</legend>
            <div className="segmented" role="radiogroup" aria-label="Спосіб оплати">
              {[['cod', 'Накладений платіж'], ['card', 'Переказ на картку']].map(([v, l]) => (
                <label key={v} className={form.payment_method === v ? 'on' : ''}><input type="radio" name="payment_method" value={v} checked={form.payment_method === v} onChange={() => set('payment_method', v)} /> {l}</label>
              ))}
            </div>
            <p className="fine">{form.payment_method === 'cod' ? `Оплата під час отримання. Комісія перевізника: ${codFee(delivery) || 'за тарифами'}.` : 'Реквізити для переказу зʼявляться після оформлення; відправляємо після зарахування.'}</p>
            {postomatCod && (
              <p className="notice postomat-cod" role="status">
                У поштоматі післяплата доступна, але оплатити замовлення потрібно онлайн у застосунку Нової пошти або NovaPay <strong>до відкриття комірки</strong>. Готівку поштомат не приймає.
              </p>
            )}
            {cutoffText(config.data?.shipping) && <p className="fine shipping-cutoff">{cutoffText(config.data?.shipping)}</p>}
            <Field id="comment" label="Коментар до замовлення (необовʼязково)"><textarea id="comment" rows="2" maxLength={500} value={form.comment} onChange={(e) => set('comment', e.target.value)} /></Field>
          </fieldset>
          <fieldset id="review">
            <legend>Перевірка</legend>
            <label className={`check ${errors.age_confirmed ? 'invalid' : ''}`}><input id="age_confirmed" type="checkbox" checked={form.age_confirmed} onChange={(e) => set('age_confirmed', e.target.checked)} {...err('age_confirmed')} /> Мені виповнилося {config.data?.min_age || 18} років</label>
            {errors.age_confirmed && <span className="error" id="age_confirmed-error" role="alert">{errors.age_confirmed}</span>}
          </fieldset>
          {narrow && (
            <section className="summary inline-summary" aria-label="Підсумок замовлення" aria-live="polite">
              <h2>Підсумок</h2>
              {summary}
              {promoBlock}
            </section>
          )}
          {failure && <div className="notice warn" role="alert" id="checkout-failure">{failure}</div>}
          {/* Згода з офертою — умова укладення договору (ст. 633 ЦК України), тож текст стоїть саме перед кнопкою. */}
          <p className="fine legal-consent">Натискаючи «Підтвердити замовлення», ви приймаєте умови <Link to="/offer">публічної оферти</Link> і погоджуєтесь на <Link to="/privacy">обробку персональних даних</Link>. <Link to="/returns">Умови повернення та обміну</Link>.</p>
          <button className="btn primary block" type="submit" disabled={sending || !quote}>{sending ? 'Оформлюємо…' : quoteError ? 'Перевірте підсумок' : quote && promo !== quote.appliedCode ? 'Перерахувати суму' : quote ? `Підтвердити замовлення на ${uah(quote.total)}` : 'Розраховуємо…'}</button>
        </form>
        {!narrow && <aside className="card summary" aria-label="Підсумок замовлення" aria-live="polite">
          <h2>Підсумок</h2>
          {summary}
          {promoBlock}
        </aside>}
      </div>
    </>
  )
}

// ------------------------------------------------------------------ статус

const STAGES = [['new', 'Отримано'], ['accepted', 'Підтверджено'], ['shipped', 'Відправлено'], ['done', 'Виконано']]

export function OrderStatus({ id }) {
  const { params } = useRoute()
  const config = useConfig()
  const order = useLoad(() => session().then(() => api(`/api/web/orders/${Number(id) || 0}`)), [id])
  const [cancelling, setCancelling] = useState(false)
  const [cancelError, setCancelError] = useState('')
  usePageMeta(`Замовлення №${id}`)
  const fresh = params.get('new') === '1'
  if (order.error?.status === 401 || order.error?.status === 404) return (
    <>
      <Breadcrumbs items={[{ label: 'Статус замовлення' }]} />
      <Empty page icon="bag" title="Замовлення не знайдено" text="Статус видно в браузері, з якого оформлено замовлення, або після входу в кабінет." action={<Link className="btn" to="/login">Увійти</Link>} />
    </>
  )
  if (order.error) return <ErrorState error={order.error} onRetry={order.reload} />
  const o = order.data
  async function cancel() {
    if (!window.confirm('Скасувати замовлення?')) return
    setCancelling(true); setCancelError('')
    try { await api(`/api/web/orders/${id}/cancel`, { method: 'POST' }); order.reload() } catch (error) { setCancelError(error.message) } finally { setCancelling(false) }
  }
  const stage = o ? (o.status === 'paid' ? 'accepted' : o.status) : 'new'
  const reached = STAGES.findIndex(([key]) => key === stage)
  const card = o?.payment_method === 'card' && o.card_number
  return (
    <>
      <Breadcrumbs items={[{ label: 'Кабінет', to: '/profile' }, { label: `Замовлення №${id}` }]} />
      <section className="card status-hero">
        {fresh && <p className="eyebrow ok">Дякуємо! Замовлення прийнято</p>}
        <h1>Статус замовлення</h1>
        <p className="muted">Номер: №{id}{o?.created_at && <> · {date(o.created_at)}</>}</p>
        {!o ? <div className="sk line" /> : o.status === 'cancelled' ? <p className="stock out">Скасовано</p> : (
          <ol className="stages">{STAGES.map(([key, label], i) => <li key={key} className={i <= reached ? 'done' : ''} aria-current={i === reached ? 'step' : undefined}>{label}</li>)}</ol>
        )}
        {o?.status_label && <p className="muted">{o.status_label}{o.tracking_number && <> · ТТН {o.tracking_number}</>}</p>}
      </section>
      {o && (
        <div className="two-col">
          <section className="card">
            <h2>Деталі</h2>
            <dl className="specs plain">
              <div><dt>Отримувач</dt><dd>{o.contact_name}<br />{o.contact_phone}</dd></div>
              <div><dt>Спосіб отримання</dt><dd>{o.delivery_method === 'courier' ? 'Курʼєр Нової пошти' : 'Нова пошта'}: {[o.city, o.address].filter(Boolean).join(', ')}</dd></div>
              <div><dt>Оплата</dt><dd>{o.payment_method === 'card' ? 'Переказ на картку' : 'Накладений платіж'}</dd></div>
            </dl>
            {card && o.status === 'new' && <div className="notice"><strong>Реквізити для переказу</strong><p>{card}{o.card_holder && <> · {o.card_holder}</>}</p><p className="fine">Відправимо після зарахування коштів.</p></div>}
            {o.can_cancel !== false && ['new', 'accepted'].includes(o.status) && <button className="btn" onClick={cancel} disabled={cancelling}>{cancelling ? 'Скасовуємо…' : 'Скасувати замовлення'}</button>}
            {cancelError && <p className="error" role="alert">{cancelError}</p>}
            <p className="fine">Питання щодо замовлення: {config.data?.contacts?.phone || 'менеджер у Telegram'}{config.data?.contacts?.bot && <> · <a href={config.data.contacts.bot} target="_blank" rel="noopener noreferrer">написати в Telegram</a></>}</p>
          </section>
          <aside className="card summary">
            <h2>Підсумок</h2>
            <ul className="mini-lines">{o.items.map((l, i) => <li key={i}><span>{l.name} × {l.qty}</span><span>{uah(Number(l.price) * l.qty)}</span></li>)}</ul>
            <dl>
              <div><dt>Товари</dt><dd>{uah(o.subtotal)}</dd></div>
              {Number(o.discount) > 0 && <div><dt>Знижка</dt><dd>−{uah(o.discount)}</dd></div>}
              <div><dt>Доставка</dt><dd>{o.shipping_promotion ? '0 грн · за рахунок магазину' : 'за тарифами НП'}</dd></div>
            </dl>
            <p className="total">Разом <strong>{uah(o.total)}</strong></p>
          </aside>
        </div>
      )}
    </>
  )
}

export { ApiError }
