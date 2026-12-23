import {CHANNELS,channelLabel,orderChannel,recipientName,customerContact,paymentMeta} from '../commerce'
import { usePagedResource } from '../components/usePagedResource'
import { Pagination, PAGE_SIZE, pageNumber } from '../components/Pagination'
import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'

import { api, isAdmin, isSysadmin } from '../api'
import { STATUS_LABELS, allowedFrom } from '../components/StatusRail'
import { OrderStatusBadge, SalesDriveStatusSelect, isNewOrderStatus } from '../components/OrderStatus'
import { Empty, ErrorBar, Field, Info, Loading, Modal, dateTime, money, useToast } from '../components/ui'
import { useFilters } from '../components/useFilters'
import { SortSelect } from '../components/Sort'
import { groupByDay, plural } from '../grouping'
import { useListPosition } from '../components/useListPosition'
import { useVisiblePolling } from '../components/useVisiblePolling'
import { ActiveFilters, PageHeader } from '../components/page'
import { EVENTS } from '../storageKeys'

// Той самий перелік, що й на сторінці замовлення.
const DELIVERY_METHODS = {
  warehouse: 'Відділення НП',
  courier: 'Курʼєр',
}

// Швидкі робочі черги — у першому рядку, бо з них починається зміна.
const QUEUES = [['', 'Усі'], ['new', 'Нові'], ['open', 'Відкриті'], ['without_tracking', 'Без накладної']]
const PAYMENT_FILTERS = { cod: 'При отриманні', card: 'Переказ за реквізитами', unknown: 'Не вказано' }
const DELIVERY_FILTERS = { warehouse: 'Відділення / поштомат', courier: 'Кур’єр', unknown: 'Не вказано' }

const LEGACY_FILTERS = [
  { value: 'new', label: 'Нове' },
  { value: 'accepted', label: 'Прийняте в роботу' },
  { value: 'paid', label: 'Оплачене' },
  { value: 'shipped', label: 'Відправлене' },
  { value: 'done', label: 'Виконане' },
  { value: 'cancelled', label: 'Скасоване' },
]

function OrderPaymentMethod({ order, compact = false }) {
  const method = ['cod','card'].includes(order.payment_method)?order.payment_method:'unknown'
  const meta = paymentMeta(method)

  return (
    <div
      className={`order-payment-method ${method}${compact ? ' compact' : ''}`}
      aria-label={`Спосіб оплати: ${meta.title}`}
    >
      <span className="order-payment-method-icon" aria-hidden="true">{meta.icon}</span>
      <span className="order-payment-method-copy">
        <small className="order-payment-method-kicker">Оплата</small>
        <strong>{meta.title}</strong>
        <small>{meta.hint}</small>
      </span>
    </div>
  )
}

function ukForm(value, one, few, many) {
  const count = Math.abs(Number(value || 0))
  const mod10 = count % 10
  const mod100 = count % 100
  if (mod10 === 1 && mod100 !== 11) return one
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return few
  return many
}

function OrderDetails({ order, onClose, onSaved, crmStatuses = [] }) {
  const notify = useToast()
  const [note, setNote] = useState(order.admin_note || '')
  const [busy, setBusy] = useState(false)

  const saveNote = async () => {
    setBusy(true)
    try {
      const updated = await api.orders.patch(order.id, { admin_note: note })
      onSaved(updated)
      notify('Нотатку збережено')
      onClose()
    } catch (err) {
      notify(err.message, 'bad')
    } finally {
      setBusy(false)
    }
  }

  const fullName = recipientName(order)
  const customer = order.user
  const contact=customerContact(customer)

  return (
    <Modal
      title={`Замовлення №${order.id}`}
      onClose={onClose}
      footer={
        <>
          <button className="btn ghost" onClick={onClose}>Закрити</button>
          <button className="btn" onClick={saveNote} disabled={busy}>Зберегти нотатку</button>
        </>
      }
    >
      <div className="stack">
        <div className="order-quick-status">
          <span className="faint">Актуальний статус</span>
          <OrderStatusBadge order={order} crmStatuses={crmStatuses} />
        </div>
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Товар</th>
                <th className="num">Шт</th>
                <th className="num">Сума</th>
              </tr>
            </thead>
            <tbody>
              {order.items.map((item, index) => (
                <tr key={item.id ?? index}>
                  <td>{item.name}</td>
                  <td className="num">{item.qty}</td>
                  <td className="num">{money(item.price * item.qty)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>

        <div className="card" style={{ background: 'var(--panel-2)' }}>
          <div className="row"><span className="u-flex-1 muted">Сума</span><span className="mono">{money(order.subtotal)}</span></div>
          {Number(order.discount) > 0 && (
            <div className="row"><span className="u-flex-1 muted">Промокод</span><span className="mono">−{money(order.discount)}</span></div>
          )}
          {Number(order.bonus_used) > 0 && (
            <div className="row"><span className="u-flex-1 muted">Бонуси</span><span className="mono">−{money(order.bonus_used)}</span></div>
          )}
          <div className="row" style={{ marginTop: 6 }}>
            <strong className="u-flex-1">До сплати</strong>
            <strong className="mono">{money(order.total)}</strong>
          </div>
        </div>

        <div className="order-quick-payment">
          <OrderPaymentMethod order={order} />
        </div>

        <div>
          <h3>Отримувач і доставка</h3>
          {/* Той самий вигляд, що й на сторінці замовлення: підпис
              зверху, значення знизу. Раніше все це йшло одним рядком
              через крапки, і телефон доводилось вишукувати очима
              посеред імені та адреси. */}
          <Info label="Прізвище, імʼя" copy={fullName}>{fullName}</Info>
          <Info label="Номер телефону" copy={order.contact_phone}>
            <a className="info-strong" href={`tel:${order.contact_phone}`}>
              {order.contact_phone}
            </a>
          </Info>
          <Info
            label={DELIVERY_METHODS[order.delivery_method] || 'Доставка'}
            copy={[order.delivery_city, order.delivery_address].filter(Boolean).join(', ')}
          >
            {order.delivery_city && <div>{order.delivery_city}</div>}
            <div className="info-strong">{order.delivery_address}</div>
            {order.shipping_promotion && <strong>Доставка за рахунок магазину · {order.shipping_promotion}</strong>}
          </Info>
          {order.tracking_number && (
            <Info label="Накладна" copy={order.tracking_number}>
              {(order.waybill_source === 'novaposhta' || String(order.crm_snapshot?.novaposhta?.ttn || '') === String(order.tracking_number)) ? (
                <a
                  className="info-strong num"
                  href={`https://novaposhta.ua/tracking/?cargo_number=${encodeURIComponent(order.tracking_number)}`}
                  target="_blank"
                  rel="noreferrer"
                >
                  {order.tracking_number}
                </a>
              ) : (
                <span className="info-strong num">{order.tracking_number}</span>
              )}
            </Info>
          )}
          <Info label="Профіль покупця">{contact}</Info><Info label="Канал продажу">{channelLabel(order)}</Info>
          <Info label="Створено">{dateTime(order.created_at)}</Info>
          {order.comment && <Info label="Коментар покупця">{order.comment}</Info>}
        </div>

        <Field label="Нотатка менеджера" hint="Видно лише в панелі, клієнт її не бачить">
          <textarea className="input" value={note} onChange={(e) => setNote(e.target.value)} />
        </Field>
      </div>
    </Modal>
  )
}

/**
 * Прокручує список до рядка замовлення й коротко його підсвічує. Клас
 * ставимо прямо на DOM: memo-рядок не мусить перерендерюватися заради
 * спалаху, а повторний перехід до того самого рядка знову його показує.
 */
function revealOrderRow(id) {
  const row = document.getElementById(`order-row-${id}`)
  if (!row) return false
  const calm = window.matchMedia?.('(prefers-reduced-motion: reduce)').matches
  row.scrollIntoView?.({ block: 'center', behavior: calm ? 'auto' : 'smooth' })
  // Фокус на номері: Enter одразу відкриває замовлення, Tab веде до його дій.
  row.querySelector('.id-tag')?.focus({ preventScroll: true })
  row.classList.remove('is-jump-target')
  void row.offsetWidth
  row.classList.add('is-jump-target')
  window.setTimeout(() => row.classList.remove('is-jump-target'), 1800)
  return true
}

/** Клавіші переходу не мають спрацьовувати, поки людина друкує чи в діалозі. */
function typingTarget(target) {
  return Boolean(target?.closest?.('input, textarea, select, [contenteditable=""], [contenteditable="true"]'))
}

function JumpNav({ kind, label, hotkey, ids, current, onJump, onOpen, openLabel }) {
  const position = ids.indexOf(current) + 1
  return (
    <div className="orders-attention-nav" role="group" aria-label={label}>
      <button type="button" className="orders-jump-step" onClick={() => onJump(kind, -1)}
              title={`Попереднє (Shift+${hotkey})`} aria-label={`${label}: попереднє`}>‹</button>
      {/* Видимий текст має входити в доступну назву (WCAG 2.5.3), тож
          контекст для читача екрана — прихованим текстом, а не aria-label. */}
      <button type="button" className="orders-jump-main" onClick={() => onJump(kind, 1)}
              title={`Наступне (${hotkey})`}>
        <span>{position ? `${position} з ${ids.length}` : 'Перейти'}</span>
        <span className="sr-only"> — {label.toLowerCase()}, наступне</span>
        <kbd aria-hidden="true">{hotkey}</kbd>
      </button>
      <button type="button" className="orders-jump-step" onClick={() => onJump(kind, 1)}
              title={`Наступне (${hotkey})`} aria-label={`${label}: наступне`} tabIndex={-1}>›</button>
      <button type="button" className="btn small orders-jump-open" onClick={() => onOpen(kind)}>{openLabel}</button>
    </div>
  )
}

function sameUnreadCounts(left, right) {
  const a = left || {}
  const b = right || {}
  const aKeys = Object.keys(a)
  const bKeys = Object.keys(b)
  if (aKeys.length !== bKeys.length) return false
  return aKeys.every((key) => Number(a[key] || 0) === Number(b[key] || 0))
}

/**
 * Окремий memo-рядок потрібен не заради мікрооптимізації. Сторінка регулярно
 * оновлює непрочитані повідомлення; раніше кожен такий poll заново рендерив
 * усі замовлення, складав довгі рядки товарів і будував рейки статусів.
 * Тепер перерендерюється лише рядок, у якого справді змінився order/unread.
 */
const OrderRow = memo(function OrderRow({
  order,
  unreadCount,
  canDelete,
  onQuickView,
  onCancel,
  onRemove,
  crmStatuses,
  onCrmStatusChange,
  returnTo,
}) {
  const itemsText = order.items.map((i) => `${i.name} ×${i.qty}`).join(', ')
  const itemQty = order.items.reduce((sum, item) => sum + Number(item.qty || 0), 0)
  const isNewOrder = isNewOrderStatus(order, crmStatuses)

  return (
    <article id={`order-row-${order.id}`} className={`order-row ${order.crm_id ? 'status-crm' : `status-${order.status}`}${isNewOrder ? ' is-new-order' : ''}${unreadCount > 0 ? ' has-unread-messages' : ''}`}>
      <div className="order-primary">
        <div className="order-id-line">
          <Link to={`/orders/${order.id}`} state={{ ordersReturn: returnTo }} className="id-tag">#{order.id}</Link>
          {unreadCount > 0 && (
            <Link
              to={`/orders/${order.id}#chat`} state={{ ordersReturn: returnTo }}
              className="order-unread"
              title={`Від клієнта ${unreadCount} ${unreadCount === 1 ? 'нове повідомлення' : 'нових повідомлення'}`}
              aria-label={`Відкрити ${unreadCount} непрочитаних повідомлень замовлення №${order.id}`}
            >
              <svg className="order-unread-icon" viewBox="0 0 16 16" aria-hidden="true">
                <path d="M3 2.5h10A1.5 1.5 0 0 1 14.5 4v6A1.5 1.5 0 0 1 13 11.5H7.2L4 14v-2.5H3A1.5 1.5 0 0 1 1.5 10V4A1.5 1.5 0 0 1 3 2.5Z" />
              </svg>
              <strong>{unreadCount}</strong>
              <span className="order-unread-label">{ukForm(unreadCount, 'нове', 'нові', 'нових')}</span>
            </Link>
          )}
        </div>
        <div className="faint">{dateTime(order.created_at)}</div>
        <strong className="order-mobile-total mono">{money(order.total)}</strong>
      </div>

      <div className="order-customer">
        <strong>{recipientName(order)}</strong><span className={"commerce-order-channel "+orderChannel(order)}>{channelLabel(order)}</span>
        <a className="faint mono order-phone" href={`tel:${order.contact_phone}`}>
          {order.contact_phone}
        </a>
      </div>

      <div className="order-items" title={itemsText}>
        <div>{itemsText}</div>
        <span className="faint">{itemQty} шт. · {order.items.length} поз.</span>
      </div>

      <div className="order-total mono">{money(order.total)}</div>

      <div className="order-payment-cell">
        <OrderPaymentMethod order={order} compact />
      </div>

      <div className="order-workflow">
        <div className="order-status-title">
          <span className="faint">Поточний статус</span>
          <OrderStatusBadge order={order} crmStatuses={crmStatuses} />
          {isNewOrder && (
            <span className="order-new-flag" title="Замовлення ще має статус «Новий»">
              <span className="order-new-flag-dot" aria-hidden="true" />
              Нове замовлення
            </span>
          )}
        </div>
        {order.crm_id ? (
          <SalesDriveStatusSelect
            order={order}
            statuses={crmStatuses}
            onChange={(option) => onCrmStatusChange(order, option)}
          />
        ) : (
          <div className="legacy-status-note">Локальне замовлення · статус ведеться в магазині</div>
        )}
        <div className="orders-actions">
          <Link className="btn small order-open" to={`/orders/${order.id}`} state={{ ordersReturn: returnTo }}>
            Відкрити
          </Link>
          <button className="btn ghost small" onClick={() => onQuickView(order)}>
            Швидкий перегляд
          </button>
          {(canDelete || (!order.crm_id && allowedFrom(order.status, order.payment_method).includes('cancelled'))) && <details className="order-maintenance">
            <summary>Інші дії</summary>
            <div className="order-maintenance-actions">
          {!order.crm_id && allowedFrom(order.status, order.payment_method).includes('cancelled') && (
            <button
              className="btn ghost small order-cancel"
              onClick={() => onCancel(order)}
            >
              Скасувати
            </button>
          )}
          {canDelete && (
            <button
              className="btn danger small"
              onClick={() => onRemove(order)}
            >
              Стерти
            </button>
          )}
            </div>
          </details>}
        </div>
      </div>
    </article>
  )
})

// Порядок списку; значення збігаються з тим, що приймає сервер.
const ORDER_SORTS = [
  ['', 'Спершу нові'],
  ['created-asc', 'Спершу старі'],
  ['total-desc', 'Сума: більші'],
  ['total-asc', 'Сума: менші'],
]

export default function Orders() {
  const navigate = useNavigate()
  const location = useLocation()
  const returnTo = location.pathname + location.search
  const notify = useToast()
  // Фільтри — в адресі сторінки. Менеджер відбирає замовлення, відкриває
  // одне, повертається — і відбір на місці. З useState він щоразу
  // скидався, а за зміну таких повернень десятки.
  const [{ status, dateFrom, dateTo, search, channel, queue, payment, delivery, sort, page: rawPage }, setFilter, resetFilters] = useFilters(
    { status: '', dateFrom: '', dateTo: '', search: '', channel:'',queue:'',payment:'',delivery:'',sort:'',page: 1 },
  )
  const setStatus = (v) => setFilter('status', v)
  const setDateFrom = (v) => setFilter('dateFrom', v)
  const setDateTo = (v) => setFilter('dateTo', v)
  const setSearch = (v) => setFilter('search', v)
  const filtered = Boolean(status || dateFrom || dateTo || search || channel || queue || payment || delivery)
  const advancedCount = [dateFrom || dateTo, channel, payment, delivery].filter(Boolean).length
  // Розгорнуто одразу, якщо відбір уже містить додаткові фільтри (посилання, повернення з картки).
  const [advancedOpen, setAdvancedOpen] = useState(() => advancedCount > 0)
  const [selected, setSelected] = useState(null)
  // Клієнт відповідає в боті, тож панель має сама помічати нові повідомлення
  const [unread, setUnread] = useState({})
  const [crmStatuses, setCrmStatuses] = useState([])
  const [crmStatusesError, setCrmStatusesError] = useState('')

  const page = pageNumber(rawPage)
  const byDate = sort === '' || sort === 'created-asc' || !ORDER_SORTS.some(([value]) => value === sort)
  // Фільтри списку — ті самі й для експорту CSV.
  const listFilters = useMemo(() => {
    const crmFilter = status.startsWith('crm:') ? status.slice(4) : ''
    const legacyFilter = status.startsWith('legacy:') ? status.slice(7)
      : LEGACY_FILTERS.some((item) => item.value === status) ? status : ''
    return { crm_status_id: crmFilter || undefined,
      status: legacyFilter || undefined, legacy_only: legacyFilter ? true : undefined,
      channel:channel || undefined,queue:queue || undefined,payment_method:payment || undefined,delivery_method:delivery || undefined,
      search: search || undefined, date_from: dateFrom || undefined, date_to: dateTo || undefined,
      sort: ORDER_SORTS.some(([value]) => value === sort) ? sort || undefined : undefined }
  }, [status, search, dateFrom, dateTo, channel, queue, payment, delivery, sort])
  const fetchPage = useCallback(() => api.orders.list({ ...listFilters,
    paginated: true, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE }), [listFilters, page])
  const [exporting, setExporting] = useState(false)
  const exportCsv = async () => {
    setExporting(true)
    try { await api.orders.exportCsv(listFilters); notify('Файл CSV завантажено: замовлення з поточними фільтрами') }
    catch (e) { notify(e.message, 'bad') }
    finally { setExporting(false) }
  }
  const { data: orders, setData: setOrders, total, loading, error, load } = usePagedResource(
    JSON.stringify([status, search, dateFrom, dateTo, channel, queue, payment, delivery, sort, page]), fetchPage, search ? 350 : 0)

  useListPosition(returnTo, orders !== null)

  const loadCrmStatuses = useCallback(async () => {
    try {
      const data = await api.orders.salesdriveStatuses()
      setCrmStatuses(Array.isArray(data?.statuses) ? data.statuses : [])
      setCrmStatusesError('')
    } catch (err) {
      // Не стираємо вже відомий довідник при короткому збої CRM: поточні
      // order.crm_status_* лишаються видимими, а менеджер бачить попередження.
      setCrmStatusesError(err.message || 'Не вдалося прочитати статуси SalesDrive')
    }
  }, [])

  useEffect(() => {
    loadCrmStatuses()
  }, [loadCrmStatuses])

  const loadUnread = useCallback(async () => {
    const next = await api.orders.unread()
    // Якщо цифри не змінились, не створюємо новий state і не запускаємо
    // зайвий рендер усієї сторінки.
    setUnread((prev) => (sameUnreadCounts(prev, next) ? prev : next))
  }, [])

  // Чат і CRM живі: unread має підтягуватися швидко, але прихована вкладка
  // не робить запитів завдяки useVisiblePolling.
  useVisiblePolling(loadUnread, 10000, { immediate: true })
  // Webhook оновлює crm_status_* у backend; список підтягує ці зміни без
  // перезавантаження сторінки. На прихованій вкладці polling зупиняється.
  useVisiblePolling(load, 15000)
  // Назви/набір статусів теж належать CRM. Вони змінюються рідко, тому
  // перечитуємо довідник окремо раз на 5 хвилин і одразу після повернення
  // на вкладку, не збільшуючи частоту важчого order-list API.
  useVisiblePolling(loadCrmStatuses, 300000)

  // Primary path: backend commit -> Redis -> authenticated SSE -> canonical
  // list reload. A tiny debounce collapses a multi-field CRM transition into
  // one request instead of refetching for every internal UPDATE.
  useEffect(() => {
    let timer = null
    const onOrderChanged = () => {
      if (timer) clearTimeout(timer)
      timer = setTimeout(() => load(), 100)
    }
    window.addEventListener(EVENTS.ordersChanged, onOrderChanged)
    return () => {
      if (timer) clearTimeout(timer)
      window.removeEventListener(EVENTS.ordersChanged, onOrderChanged)
    }
  }, [load])

  // NotificationCenter remains a second independent invalidation path for
  // safety poll списку. Використовуємо її лише як invalidation-сигнал і
  // перечитуємо API — payload toast-а ніколи не стає джерелом order data.
  useEffect(() => {
    const onFreshNotification = (event) => {
      const items = Array.isArray(event.detail?.items) ? event.detail.items : []
      if (items.some((item) => item.kind === 'order.created')) load()
      if (items.some((item) => item.kind === 'order.message')) loadUnread().catch(() => {})
    }
    window.addEventListener(EVENTS.notificationsFresh, onFreshNotification)
    return () => window.removeEventListener(EVENTS.notificationsFresh, onFreshNotification)
  }, [load, loadUnread])

  const changeStatus = useCallback(async (order, next) => {
    // Відправлення потребує накладної, а вікно для неї — на сторінці
    // замовлення. Без цього менеджер тиснув би тут і отримував відмову.
    if (next === 'shipped') {
      navigate(`/orders/${order.id}?ship=1`)
      return
    }

    const previousStatus = order.status
    setOrders((list) => list?.map((o) => (
      o.id === order.id ? { ...o, status: next } : o
    )))
    try {
      await api.orders.patch(order.id, { status: next })
      notify(`Замовлення №${order.id}: ${STATUS_LABELS[next]}`)
    } catch (err) {
      // Відкочуємо тільки змінений рядок. Знімок усього масиву робив callback
      // залежним від orders і ламав memo-оптимізацію рядків.
      setOrders((list) => list?.map((o) => (
        o.id === order.id ? { ...o, status: previousStatus } : o
      )))
      notify(err.message, 'bad')
    }
  }, [navigate, notify])

  const changeCrmStatus = useCallback(async (order, option) => {
    const previousId = order.crm_status_id
    const previousName = order.crm_status_name
    setOrders((list) => list?.map((o) => o.id === order.id ? { ...o, crm_status_id: String(option.id), crm_status_name: option.name } : o))
    try {
      const updated = await api.orders.salesdriveStatus(order.id, option.id)
      setOrders((list) => list?.map((o) => o.id === order.id ? updated : o))
      notify(`Замовлення №${order.id}: ${option.name}`)
    } catch (err) {
      setOrders((list) => list?.map((o) => o.id === order.id ? { ...o, crm_status_id: previousId, crm_status_name: previousName } : o))
      notify(err.message, 'bad')
    }
  }, [notify])

  /** Видалення замовлення. Тільки системний адміністратор.
   *
   * Менеджерам цього не дають навмисно: замовлення — первинний документ.
   * Помилкове скасовують статусом, так лишається слід. Стирати доводиться
   * хіба що тестові записи після налаштування.
   */
  const cancelOrder = useCallback(async (order) => {
    // Підтвердження тут не формальність: скасування повертає товар на
    // склад і бонуси клієнту, а зворотного шляху зі «Скасованого» немає.
    if (!window.confirm(
      `Скасувати замовлення №${order.id} на ${money(order.total)}? `
      + 'Товар повернеться в наявність, бонуси — клієнту. '
      + 'Повернути замовлення в роботу після цього не можна.',
    )) return
    await changeStatus(order, 'cancelled')
  }, [changeStatus])

  const removeOrder = useCallback(async (order) => {
    if (!window.confirm(
      `Стерти замовлення №${order.id} на ${money(order.total)}? ` +
      'Відновити можна буде лише з резервної копії.',
    )) return
    try {
      await api.ordersAdmin.remove(order.id)
      notify(`Замовлення №${order.id} стерто`)
      load()
    } catch (err) {
      notify(err.message, 'bad')
    }
  }, [load, notify])

  const purgeAll = async () => {
    // Два питання поспіль, і друге — з переписуванням. Дія стирає ще й
    // підсумки клієнтів, і повернути це можна лише з копії.
    if (!window.confirm('Стерти ВСІ замовлення разом із підсумками клієнтів?')) return
    const typed = window.prompt('Це незворотно. Введіть DELETE ALL для підтвердження:')
    if (typed !== 'DELETE ALL') {
      if (typed !== null) notify('Підтвердження не збіглося — нічого не стерто', 'bad')
      return
    }
    try {
      const result = await api.ordersAdmin.purge()
      notify(`Стерто замовлень: ${result.removed}`)
      load()
    } catch (err) {
      notify(err.message, 'bad')
    }
  }

  // Роль однакова для всіх рядків. Не читаємо й не JSON.parse-имо session
  // з localStorage всередині map для кожного замовлення.
  const canDelete = isSysadmin()
  // Summary описує саме видимий список. Якщо активний пошук/фільтр, не
  // обіцяємо «2 непрочитаних нижче», коли ці два замовлення відфільтровані.
  const unreadTotal = orders?.reduce((sum, order) => sum + Number(unread[order.id] || 0), 0) || 0
  const unreadOrders = orders?.filter((order) => Number(unread[order.id] || 0) > 0).length || 0
  const newOrders = orders?.filter((order) => isNewOrderStatus(order, crmStatuses)).length || 0

  // Швидкий перехід: кнопки над списком і клавіші N / M (Shift — назад)
  // по черзі ведуть до нових замовлень і до непрочитаних чатів. Клавіші
  // фізичні (event.code), тож працюють і в українській розкладці.
  const newIds = useMemo(() => (orders || []).filter((order) => isNewOrderStatus(order, crmStatuses)).map((order) => order.id), [orders, crmStatuses])
  const unreadIds = useMemo(() => (orders || []).filter((order) => Number(unread[order.id] || 0) > 0).map((order) => order.id), [orders, unread])
  // Непрочитані з інших сторінок чи поза фільтром: туди ведемо одразу в чат.
  const unreadElsewhere = useMemo(() => {
    const visible = new Set((orders || []).map((order) => String(order.id)))
    return Object.entries(unread)
      .filter(([id, count]) => Number(count) > 0 && !visible.has(String(id)))
      .map(([id, count]) => ({ id: Number(id), count: Number(count) }))
      .sort((a, b) => b.id - a.id)
  }, [orders, unread])
  const elsewhereTotal = unreadElsewhere.reduce((sum, item) => sum + item.count, 0)
  const [jump, setJump] = useState({ new: null, unread: null })

  const openOrder = useCallback((id, chat) => {
    navigate(`/orders/${id}${chat ? '#chat' : ''}`, { state: { ordersReturn: returnTo } })
  }, [navigate, returnTo])

  const jumpTo = useCallback((kind, step = 1) => {
    const ids = kind === 'new' ? newIds : unreadIds
    if (!ids.length) {
      if (kind === 'unread' && unreadElsewhere.length) openOrder(unreadElsewhere[0].id, true)
      return
    }
    const at = ids.indexOf(jump[kind])
    const index = at < 0 ? (step > 0 ? 0 : ids.length - 1) : (at + step + ids.length) % ids.length
    setJump((prev) => ({ ...prev, [kind]: ids[index] }))
    revealOrderRow(ids[index])
  }, [newIds, unreadIds, unreadElsewhere, jump, openOrder])

  const openJump = useCallback((kind) => {
    const ids = kind === 'new' ? newIds : unreadIds
    const id = ids.includes(jump[kind]) ? jump[kind] : ids[0]
    if (id) openOrder(id, kind === 'unread')
  }, [newIds, unreadIds, jump, openOrder])

  // Слухач клавіш один на сторінку, а перехід — завжди з актуальним списком:
  // ефект із новим jumpTo запускається вже після рендера, і натискання в цю
  // мить потрапило б до старого обробника з порожнім переліком.
  const jumpRef = useRef(jumpTo)
  jumpRef.current = jumpTo

  useEffect(() => {
    const onKey = (event) => {
      if (event.defaultPrevented || event.repeat || event.ctrlKey || event.metaKey || event.altKey) return
      if (typingTarget(event.target) || document.querySelector('[aria-modal="true"]')) return
      const kind = event.code === 'KeyN' ? 'new' : event.code === 'KeyM' ? 'unread' : ''
      if (!kind) return
      event.preventDefault()
      jumpRef.current(kind, event.shiftKey ? -1 : 1)
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [])


  // Кожен активний фільтр — окремий чип: видно, чим звужено список, і
  // прибрати можна будь-який один, не скидаючи решту.
  const statusLabel = (() => {
    if (!status) return ''
    const [source, id] = status.includes(':') ? status.split(':') : ['legacy', status]
    if (source === 'crm') return crmStatuses.find((item) => String(item.id) === id)?.name || `CRM #${id}`
    return LEGACY_FILTERS.find((item) => item.value === id)?.label || id
  })()
  const dateLabel = dateFrom && dateTo ? `${dateFrom} — ${dateTo}` : dateFrom ? `від ${dateFrom}` : dateTo ? `до ${dateTo}` : ''
  const activeFilters = [
    search && { key: 'search', label: `Пошук: «${search}»`, onClear: () => setFilter('search', '') },
    status && { key: 'status', label: `Статус: ${statusLabel}`, onClear: () => setFilter('status', '') },
    queue && { key: 'queue', label: `Черга: ${QUEUES.find(([value]) => value === queue)?.[1] || queue}`, onClear: () => setFilter('queue', '') },
    dateLabel && { key: 'dates', label: `Дати: ${dateLabel}`, onClear: () => setFilter({ dateFrom: '', dateTo: '' }) },
    channel && { key: 'channel', label: `Канал: ${CHANNELS.find(([key]) => key === channel)?.[1] || channel}`, onClear: () => setFilter('channel', '') },
    payment && { key: 'payment', label: `Оплата: ${PAYMENT_FILTERS[payment] || payment}`, onClear: () => setFilter('payment', '') },
    delivery && { key: 'delivery', label: `Доставка: ${DELIVERY_FILTERS[delivery] || delivery}`, onClear: () => setFilter('delivery', '') },
  ].filter(Boolean)

  return (
    <>
      <PageHeader
        help="orders"
        title="Замовлення"
        description="Продажі Mini App і бота: контакти, оплата, доставка та актуальні статуси"
        actions={isAdmin() && (
          <button className="btn ghost" onClick={exportCsv} disabled={exporting}
            title="Усі замовлення з поточними фільтрами й порядком, файл для Excel">
            {exporting ? 'Готуємо файл…' : 'Експорт CSV'}
          </button>
        )}
      />

      <div className="orders-toolbar">
        <div className="orders-filters">
          <label className="filter-field filter-search">
            <span>Пошук</span>
            <input
              className="input"
              type="search"
              maxLength={160} placeholder="№, ПІБ, телефон або ТТН"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
            />
          </label>
          <label className="filter-field filter-status">
            <span>Статус</span>
            <select
              className="input"
              value={status && !status.includes(':') ? `legacy:${status}` : status}
              onChange={(e) => setStatus(e.target.value)}
            >
              <option value="">Усі статуси</option>
              {crmStatuses.length > 0 && (
                <optgroup label="SalesDrive">
                  {crmStatuses.map((item) => (
                    <option key={item.id} value={`crm:${item.id}`}>{item.name}</option>
                  ))}
                </optgroup>
              )}
              <optgroup label="Локальні (старі замовлення)">
                {LEGACY_FILTERS.map((item) => (
                  <option key={item.value} value={`legacy:${item.value}`}>{item.label}</option>
                ))}
              </optgroup>
            </select>
            {crmStatusesError && <small className="filter-status-warning">CRM недоступна: показуємо останні збережені статуси</small>}
          </label>
          <SortSelect className="filter-sort" value={ORDER_SORTS.some(([value]) => value === sort) ? sort : ''}
            onChange={(value) => setFilter('sort', value)} options={ORDER_SORTS} />
          <div className="filter-field filter-queue">
            <span id="orders-queue-label">Черга</span>
            <div className="segmented" role="group" aria-labelledby="orders-queue-label">
              {QUEUES.map(([value, label]) => (
                <button key={value || 'all'} type="button" aria-pressed={queue === value} onClick={() => setFilter('queue', value)}>
                  {label}
                </button>
              ))}
            </div>
          </div>
        </div>
        <div className="orders-toolbar-actions">
          <button
            type="button"
            className={`btn ghost small orders-more-filters${advancedCount ? ' has-filters' : ''}`}
            aria-expanded={advancedOpen}
            aria-controls="orders-advanced-filters"
            onClick={() => setAdvancedOpen((open) => !open)}
          >
            Додаткові фільтри{advancedCount ? ` (${advancedCount})` : ''}
          </button>
          <button className="btn ghost small" onClick={() => { load(); loadCrmStatuses() }}>Оновити</button>
          {isSysadmin() && (
            <details className="orders-maintenance"><summary>Обслуговування</summary><button className="btn danger small" onClick={purgeAll}>
              Стерти всі
            </button></details>
          )}
        </div>
        {/* Згорнута панель лишається в DOM: значення живуть в адресі, і
            після розгортання видно те саме, що вже відфільтровано. */}
        <div className="commerce-order-filters" id="orders-advanced-filters" hidden={!advancedOpen}>
          <label className="filter-field filter-date">
            <span>Від</span>
            <input
              className="input"
              type="date"
              value={dateFrom}
              max={dateTo || undefined}
              onChange={(e) => setDateFrom(e.target.value)}
            />
          </label>
          <label className="filter-field filter-date">
            <span>До</span>
            <input
              className="input"
              type="date"
              value={dateTo}
              min={dateFrom || undefined}
              onChange={(e) => setDateTo(e.target.value)}
            />
          </label>
          <label className="filter-field"><span>Канал продажу</span><select className="input" value={channel} onChange={event=>setFilter('channel',event.target.value)}><option value="">Усі канали</option>{CHANNELS.map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
          <label className="filter-field"><span>Оплата</span><select className="input" value={payment} onChange={event=>setFilter('payment',event.target.value)}><option value="">Усі способи</option>{Object.entries(PAYMENT_FILTERS).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
          <label className="filter-field"><span>Доставка</span><select className="input" value={delivery} onChange={event=>setFilter('delivery',event.target.value)}><option value="">Усі способи</option>{Object.entries(DELIVERY_FILTERS).map(([key,label])=><option key={key} value={key}>{label}</option>)}</select></label>
        </div>
      </div>

      <ActiveFilters
        label="Активні фільтри замовлень"
        items={activeFilters}
        onResetAll={resetFilters}
      />

      <ErrorBar error={error} />
      {error && <div className="row"><span className="faint">{orders ? 'Показано попередні дані. Вони можуть бути застарілими.' : 'Дані не завантажено.'}</span><button className="btn ghost small" disabled={loading} onClick={load}>Спробувати ще раз</button></div>}
      {loading && orders && <p className="faint" role="status">Оновлюємо…</p>}
      {orders && <Pagination page={page} total={total} count={orders.length} loading={loading} onPage={(v) => setFilter('page', v)} />}

      {!orders ? (
        loading ? <Loading /> : null
      ) : orders.length === 0 && error ? null : orders.length === 0 ? (
        /* Порожньо через фільтр і порожньо взагалі — різні речі, а текст
           був один. Менеджер відбирав за датою, нічого не знаходив і читав
           «щойно клієнт оформить замовлення, воно зʼявиться тут» — тобто
           панель повідомляла, що замовлень у магазині немає жодного. */
        filtered ? (
          <Empty title="Нічого не знайдено">
            За цим відбором замовлень немає. Спробуйте розширити діапазон
            дат або очистити пошук.
            <div className="u-mt-3">
              <button className="btn ghost small" onClick={resetFilters}>
                Скинути відбір
              </button>
            </div>
          </Empty>
        ) : (
          <Empty title="Замовлень немає">
            Замовлення із сайту, Mini App і бота з’являються в цьому списку.
          </Empty>
        )
      ) : (
        <section className="orders-panel" aria-label="Список замовлень">
          {(newOrders > 0 || unreadTotal > 0 || elsewhereTotal > 0) && (
            <div className="orders-attention-summary" role="region" aria-label="Замовлення, що потребують уваги">
              {newOrders > 0 && (
                <div className="orders-attention-item new-orders">
                  <span className="orders-attention-dot" aria-hidden="true" />
                  <span className="orders-attention-copy">
                    <strong>{newOrders} {ukForm(newOrders, 'нове замовлення', 'нові замовлення', 'нових замовлень')}</strong>
                    <small>Ще мають початковий статус «Новий»</small>
                  </span>
                  <JumpNav kind="new" label="Нові замовлення" hotkey="N" ids={newIds} current={jump.new}
                           onJump={jumpTo} onOpen={openJump} openLabel="Відкрити" />
                  {queue !== 'new' && (
                    <button type="button" className="btn ghost small" onClick={() => setFilter('queue', 'new')}>
                      Лише нові
                    </button>
                  )}
                </div>
              )}
              {(unreadTotal > 0 || elsewhereTotal > 0) && (
                <div className="orders-attention-item unread-messages">
                  <span className="orders-attention-message" aria-hidden="true">💬</span>
                  <span className="orders-attention-copy">
                    {unreadTotal > 0 ? (
                      <>
                        <strong>{unreadTotal} {ukForm(unreadTotal, 'непрочитане повідомлення', 'непрочитані повідомлення', 'непрочитаних повідомлень')}</strong>
                        <small>
                          У {unreadOrders} {ukForm(unreadOrders, 'замовленні', 'замовленнях', 'замовленнях')} на цій сторінці
                          {elsewhereTotal > 0 && ` · ще ${elsewhereTotal} поза нею`}
                        </small>
                      </>
                    ) : (
                      <>
                        <strong>{elsewhereTotal} {ukForm(elsewhereTotal, 'непрочитане повідомлення', 'непрочитані повідомлення', 'непрочитаних повідомлень')}</strong>
                        <small>
                          У {unreadElsewhere.length} {ukForm(unreadElsewhere.length, 'замовленні', 'замовленнях', 'замовленнях')} поза цією сторінкою чи фільтром
                        </small>
                      </>
                    )}
                  </span>
                  {unreadTotal > 0 ? (
                    <JumpNav kind="unread" label="Непрочитані повідомлення" hotkey="M" ids={unreadIds} current={jump.unread}
                             onJump={jumpTo} onOpen={openJump} openLabel="Відкрити чат" />
                  ) : (
                    <div className="orders-attention-nav">
                      <button type="button" className="btn small orders-jump-open" onClick={() => jumpTo('unread', 1)}
                              title="Відкрити найновіший непрочитаний чат (M)">
                        Чат №{unreadElsewhere[0].id} <kbd aria-hidden="true">M</kbd>
                      </button>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          <div className="orders-list-head" aria-hidden="true">
            <span>Замовлення</span>
            <span>Клієнт</span>
            <span>Склад</span>
            <span className="num">Сума</span>
            <span>Оплата</span>
            <span>Статус і дії</span>
          </div>

          <div className="orders-list">
            {/* За датою — з заголовками днів; за сумою дні перемішані, тож суцільним списком. */}
            {(byDate ? groupByDay(orders) : [{ key: 'all', items: orders }]).map((group) => (
              <div className="orders-day" key={group.key} role={byDate ? 'group' : undefined} aria-label={byDate ? group.label : undefined}>
                {byDate && (
                  <h2 className="orders-day-head">
                    <span>{group.label}</span>
                    <span className="faint">{group.items.length} {plural(group.items.length, ['замовлення', 'замовлення', 'замовлень'])}{group.items.length > 1 ? ` · ${money(group.items.reduce((sum, order) => sum + Number(order.total || 0), 0))}` : ''}</span>
                  </h2>
                )}
                {group.items.map((order) => (
                  <OrderRow
                    key={order.id}
                    order={order}
                    returnTo={returnTo}
                    unreadCount={Number(unread[order.id] || 0)}
                    canDelete={canDelete}
                    onQuickView={setSelected}
                    onCancel={cancelOrder}
                    onRemove={removeOrder}
                    crmStatuses={crmStatuses}
                    onCrmStatusChange={changeCrmStatus}
                  />
                ))}
              </div>
            ))}
          </div>
        </section>
      )}

      {selected && (
        <OrderDetails
          order={selected}
          onClose={() => setSelected(null)}
          onSaved={(updated) =>
            setOrders((list) => list.map((o) => (o.id === updated.id ? updated : o)))
          }
          crmStatuses={crmStatuses}
        />
      )}
    </>
  )
}
