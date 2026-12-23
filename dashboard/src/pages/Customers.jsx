import { customerName, customerSubtitle } from '../commerce'
import { Link } from 'react-router-dom'
import { usePagedResource } from '../components/usePagedResource'
import { Pagination, PAGE_SIZE, pageNumber } from '../components/Pagination'
import { useCallback, useEffect, useState } from 'react'

import { api, isAdmin } from '../api'
import { useFilters } from '../components/useFilters'
import { SortSelect, SortableTh } from '../components/Sort'
import { OrderStatusBadge } from '../components/OrderStatus'
import { Empty, ErrorBar, Field, Loading, Modal, date, money, useToast } from '../components/ui'
import { useVisiblePolling } from '../components/useVisiblePolling'
import { FilterBar, PageHeader } from '../components/page'
import { StateBadge } from '../components/StateBadge'
import { EVENTS } from '../storageKeys'

export function BonusForm({ customer, onClose, onSaved }) {
  const notify = useToast()
  const [amount, setAmount] = useState('')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const save = async () => {
    if (busy) return
    setBusy(true)
    setError('')
    try {
      const updated = await api.customers.patch(customer.id, {
        // Сервер приймає суму з точністю до копійки.
        bonus_delta: Math.round(Number(amount) * 100) / 100,
        bonus_reason: 'manual',
      })
      onSaved(updated)
      notify('Бонусний баланс змінено')
      onClose()
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal
      title="Змінити бонуси"
      onClose={onClose}
      footer={
        <>
          <button className="btn ghost" onClick={onClose}>Скасувати</button>
          <button className="btn" onClick={save} disabled={busy || !amount || Number(amount) === 0}>
            {busy ? 'Застосовуємо…' : 'Застосувати'}
          </button>
        </>
      }
    >
      <div className="stack">
        <ErrorBar error={error} />
        <p className="muted u-m-0">
          Поточний баланс: <span className="mono">{money(customer.bonus_balance)}</span>
        </p>
        <Field label="Сума" hint="Додатне число нараховує бонуси, від'ємне — списує">
          <input
            className="input"
            type="number"
            value={amount}
            onChange={(e) => setAmount(e.target.value)}
            autoFocus
          />
        </Field>
      </div>
    </Modal>
  )
}

function CustomerOrders({ customer, onClose }) {
  const [page, setPage] = useState(1)
  const [identity, setIdentity] = useState(null)
  const [identityError, setIdentityError] = useState('')
  useEffect(() => {
    let cancelled = false
    api.customers.identity(customer.id)
      .then(data => { if (!cancelled) setIdentity(data) })
      .catch(err => { if (!cancelled) setIdentityError(err.message) })
    return () => { cancelled = true }
  }, [customer.id])
  const fetchOrders = useCallback(() => api.customers.orders(customer.id, {
    paginated: true, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE,
  }), [customer.id, page])
  const fetchSaved = useCallback(async () => {
    const items = await api.customers.wishlists(customer.id)
    return { items, total: items.length }
  }, [customer.id])
  const { data: orders, total, loading: ordersLoading, error: ordersError, load: loadOrders } = usePagedResource(
    JSON.stringify([customer.id, page]), fetchOrders)
  const { data: saved, loading: savedLoading, error: savedError, load: loadSaved } = usePagedResource(
    String(customer.id), fetchSaved)

  useEffect(() => {
    let timer = null
    const onOrderChanged = (event) => {
      if (Number(event.detail?.userId) !== Number(customer.id)) return
      if (timer) clearTimeout(timer)
      timer = setTimeout(loadOrders, 100)
    }
    window.addEventListener(EVENTS.ordersChanged, onOrderChanged)
    return () => {
      if (timer) clearTimeout(timer)
      window.removeEventListener(EVENTS.ordersChanged, onOrderChanged)
    }
  }, [customer.id, loadOrders])

  return (
    <Modal title={`Клієнт: ${customerName(customer)}`} onClose={onClose}>
      {/* UI-018: хто це й наскільки активний — до історії замовлень. */}
      <dl className="order-summary customer-summary" aria-label="Підсумок клієнта">
        <div><dt>Контакт</dt><dd>{customerSubtitle(customer)}</dd></div>
        <div><dt>Замовлень</dt><dd className="num">{customer.orders_count ?? '—'}</dd></div>
        <div><dt>Витрачено</dt><dd className="num">{customer.total_spent != null ? money(customer.total_spent) : '—'}</dd></div>
        <div><dt>Бонуси</dt><dd className="num">{customer.bonus_balance != null ? money(customer.bonus_balance) : '—'}</dd></div>
        {customer.is_blocked && <div><dt>Доступ</dt><dd><StateBadge tone="danger">заблокований</StateBadge></dd></div>}
      </dl>
      <ErrorBar error={identityError} />
      <p className="u-mt-0"><Link to={`/customers/${customer.id}`}>Відкрити повну картку клієнта →</Link></p>
      {identity?.linked && <div className="notice u-mb-3" role="status">
        <strong>Повʼязаний профіль покупця</strong>
        <p className="u-my-2">
          {identity.google_connected ? 'Google підтверджено' : 'Google не підключено'}
          {identity.telegram_connected ? ' · Telegram привʼязано' : ''}
          {identity.email ? ` · ${identity.email}` : ''}
        </p>
        <p className="u-my-2">Повʼязані записи покупця: {identity.user_ids.join(', ')}.</p>
        <small>Показано обʼєднану історію. Бонусні баланси кожного запису ведуться окремо.</small>
      </div>}
      <ErrorBar error={ordersError} />
      {ordersError && <div className="row"><span className="faint">{orders ? 'Попередні замовлення можуть бути застарілими.' : 'Замовлення не завантажено.'}</span><button className="btn ghost small" disabled={ordersLoading} onClick={loadOrders}>Оновити замовлення</button></div>}
      {orders && <Pagination page={page} total={total} count={orders.length} loading={ordersLoading} onPage={setPage} />}
      {!orders ? (
        ordersLoading ? <Loading rows={3} /> : null
      ) : orders.length === 0 && ordersError ? null : orders.length === 0 ? (
        <p className="muted">Клієнт ще нічого не замовляв.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>№</th>
                <th>Дата</th>
                <th>Склад</th>
                <th className="num">Сума</th>
                <th>Статус</th>
              </tr>
            </thead>
            <tbody>
              {orders.map((o) => (
                <tr key={o.id}>
                  <td className="id-tag">#{o.id}</td>
                  <td className="faint">{date(o.created_at)}</td>
                  <td className="faint">{o.items.map((i) => `${i.name} ×${i.qty}`).join(', ')}</td>
                  <td className="num">{money(o.total)}</td>
                  <td><OrderStatusBadge order={o} compact /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <h3 className="u-mt-5">Збережені списки</h3>
      <ErrorBar error={savedError} />
      {savedError && <div className="row"><span className="faint">{saved ? 'Попередні списки можуть бути застарілими.' : 'Списки не завантажено.'}</span><button className="btn ghost small" disabled={savedLoading} onClick={loadSaved}>Оновити списки</button></div>}
      {savedLoading && !saved && <Loading rows={2} />}
      {saved && !savedError && !saved.some((w) => w.products.length > 0) && <p className="faint">Збережених товарів немає.</p>}
      {saved && saved.some((w) => w.products.length > 0) && (
        <div className="u-mt-5">
          <h3 style={{ marginBottom: 6 }}>Відкладене</h3>
          <p className="faint u-mt-0">
            Товари, які клієнт зберіг на потім. Якщо чогось немає в наявності —
            це привід написати, коли з'явиться.
          </p>
          {saved.filter((w) => w.products.length > 0).map((list) => (
            <div key={list.id} style={{ marginBottom: 10 }}>
              <div className="faint">{list.name} · {list.size}</div>
              <ul style={{ margin: '4px 0 0', paddingLeft: 18 }}>
                {list.products.map((p) => (
                  <li key={p.id}>
                    {p.name} — {money(p.price)}
                    {!p.is_active && <StateBadge tone="danger" className="inline-badge">прихований</StateBadge>}
                    {p.is_active && p.stock === 0 && (
                      <StateBadge tone="warning" className="inline-badge">немає в наявності</StateBadge>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      )}
    </Modal>
  )
}

// Сегменти: значення збігаються з тим, що приймає сервер; третій елемент — підказка.
const CUSTOMER_SEGMENTS = [
  ['', 'Усі', 'Усі клієнти'],
  ['buyers', 'Купували', 'Мають хоча б одне замовлення'],
  ['repeat', 'Постійні', 'Два й більше замовлень'],
  ['no_orders', 'Без замовлень', 'Запустили бота чи увійшли на сайт, але ще не купували'],
  ['telegram', 'Telegram', 'Писали боту або відкривали Mini App'],
  ['website', 'Сайт', 'Мають обліковий запис на сайті (вхід через Google)'],
  ['blocked', 'Заблоковані', 'Заблоковані менеджером'],
]

// Порядок списку; значення збігаються з тим, що приймає сервер.
const CUSTOMER_SORTS = [
  ['', 'Спершу нові'],
  ['created-asc', 'Спершу давні'],
  ['spent-desc', 'Витратили найбільше'],
  ['spent-asc', 'Витратили найменше'],
  ['orders-desc', 'Найбільше замовлень'],
  ['orders-asc', 'Найменше замовлень'],
  ['seen-desc', 'Нещодавно активні'],
]

export default function Customers() {
  const notify = useToast()
  const [{ search, sort: rawSort, segment: rawSegment, page: rawPage }, setQuery, resetFilters] = useFilters({ search: '', sort: '', segment: '', page: 1 })
  const segment = CUSTOMER_SEGMENTS.some(([value]) => value === rawSegment) ? rawSegment : ''
  const setSearch = (v) => setQuery('search', v)
  // Невідоме значення з адреси (стара закладка, ручне редагування) — порядок за замовчуванням.
  const sort = CUSTOMER_SORTS.some(([value]) => value === rawSort) ? rawSort : ''
  const setSort = (v) => setQuery('sort', v)
  const [bonusFor, setBonusFor] = useState(null)
  const [ordersFor, setOrdersFor] = useState(null)

  const page = pageNumber(rawPage)
  const fetchPage = useCallback(() => api.customers.list({ search: search || undefined, sort: sort || undefined,
    segment: segment || undefined, paginated: true, limit: PAGE_SIZE, offset: (page - 1) * PAGE_SIZE }), [search, sort, segment, page])
  const { data: customers, setData: setCustomers, total, meta, loading, error, load } = usePagedResource(
    JSON.stringify([search, sort, segment, page]), fetchPage, search ? 350 : 0)
  const [exporting, setExporting] = useState(false)
  const exportCsv = async () => {
    setExporting(true)
    try { await api.customers.exportCsv({ search: search || undefined, sort: sort || undefined, segment: segment || undefined }); notify('Файл CSV завантажено') }
    catch (e) { notify(e.message, 'bad') }
    finally { setExporting(false) }
  }
  // Лічильники лишаються видимими, поки вантажиться інший сегмент.
  const [segmentCounts, setSegmentCounts] = useState(null)
  useEffect(() => { if (meta?.segments) setSegmentCounts(meta.segments) }, [meta])

  useVisiblePolling(load, 30000)

  useEffect(() => {
    let timer = null
    const onOrderChanged = () => {
      if (timer) clearTimeout(timer)
      timer = setTimeout(() => load(), 150)
    }
    window.addEventListener(EVENTS.ordersChanged, onOrderChanged)
    return () => {
      if (timer) clearTimeout(timer)
      window.removeEventListener(EVENTS.ordersChanged, onOrderChanged)
    }
  }, [load])

  // Вибір для групових дій — лише на поточній сторінці: зміна фільтра чи сторінки його скидає.
  const [selected, setSelected] = useState(() => new Set())
  const [bulkBusy, setBulkBusy] = useState(false)
  const [bulkBonus, setBulkBonus] = useState('')
  const selectionKey = JSON.stringify([search, sort, segment, page])
  useEffect(() => { setSelected(new Set()); setBulkBonus('') }, [selectionKey])
  const visibleIds = (customers || []).map((c) => c.id)
  const allSelected = visibleIds.length > 0 && visibleIds.every((id) => selected.has(id))
  const toggleOne = (id) => setSelected((current) => {
    const next = new Set(current)
    if (next.has(id)) next.delete(id); else next.add(id)
    return next
  })
  const toggleAll = () => setSelected(allSelected ? new Set() : new Set(visibleIds))
  const runBulk = async (action) => {
    const ids = visibleIds.filter((id) => selected.has(id))
    if (!ids.length || bulkBusy) return
    const amount = Number(String(bulkBonus).replace(',', '.'))
    if (action === 'bonus' && !(amount > 0)) { notify('Вкажіть, скільки бонусів нарахувати', 'bad'); return }
    const question = action === 'block'
      ? `Заблокувати вибраних клієнтів (${ids.length})? Вони не зможуть користуватися ботом і Mini App, доки доступ не відновлять.`
      : action === 'bonus' ? `Нарахувати по ${amount} бонусів кожному з ${ids.length} вибраних клієнтів?` : null
    if (question && !window.confirm(question)) return
    setBulkBusy(true)
    try {
      const result = await api.customers.bulk({ ids, action, ...(action === 'bonus' ? { bonus_delta: amount, bonus_reason: 'manual' } : {}) })
      const done = result.changed.length
      const verb = action === 'block' ? 'Заблоковано' : action === 'unblock' ? 'Доступ відновлено' : 'Бонуси нараховано'
      notify(`${verb}: ${done}${result.skipped.length ? ` · без змін: ${result.skipped.length}` : ''}`)
      setSelected(new Set()); setBulkBonus('')
      await load()
    } catch (e) {
      notify(e.message, 'bad')
    } finally {
      setBulkBusy(false)
    }
  }

  const toggleBlock = async (customer) => {
    // Блокування закриває клієнту бота й Mini App, тож без підтвердження його не робимо.
    if (!customer.is_blocked && !window.confirm(`Заблокувати ${customerName(customer)}? Клієнт не зможе користуватися ботом і Mini App, доки доступ не відновлять.`)) return
    try {
      const updated = await api.customers.patch(customer.id, { is_blocked: !customer.is_blocked })
      setCustomers((list) => list.map((c) => (c.id === updated.id ? { ...c, ...updated } : c)))
      notify(updated.is_blocked ? 'Клієнта заблоковано' : 'Доступ відновлено')
    } catch (err) {
      notify(err.message, 'bad')
    }
  }

  return (
    <>
      <PageHeader
        help="customers"
        title="Клієнти"
        description="Історія покупок, бонуси та реферальні коди"
        actions={isAdmin() && (
          <button className="btn ghost" onClick={exportCsv} disabled={exporting}
            title="Усі клієнти з поточним пошуком, сегментом і порядком, файл для Excel">
            {exporting ? 'Готуємо файл…' : 'Експорт CSV'}
          </button>
        )}
      />

      <FilterBar label="Пошук клієнтів" activeCount={(search ? 1 : 0) + (segment ? 1 : 0)} onReset={resetFilters}>
        <input
          className="input"
          type="search"
          aria-label="Пошук клієнта"
          placeholder="Ім'я, email, username або телефон"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <SortSelect value={sort} onChange={setSort} options={CUSTOMER_SORTS} />
      </FilterBar>
      <div className="segmented customer-segments" role="group" aria-label="Сегмент клієнтів">
        {CUSTOMER_SEGMENTS.map(([value, label, hint]) => (
          <button key={value || 'all'} type="button" aria-pressed={segment === value} title={hint}
            onClick={() => setQuery('segment', value)}>
            {label}
            {value && segmentCounts && <span className="segment-count">{segmentCounts[value] ?? 0}</span>}
          </button>
        ))}
      </div>

      <ErrorBar error={error} />
      {error && <div className="row"><span className="faint">{customers ? 'Показано попередні дані. Вони можуть бути застарілими.' : 'Дані не завантажено.'}</span><button className="btn ghost small" disabled={loading} onClick={load}>Спробувати ще раз</button></div>}
      {loading && customers && <p className="faint" role="status">Оновлюємо…</p>}
      {customers && <Pagination page={page} total={total} count={customers.length} loading={loading} onPage={(v) => setQuery('page', v)} />}

      {!customers ? (
        loading ? <Loading /> : null
      ) : customers.length === 0 && error ? null : customers.length === 0 ? (
        search ? (
          <Empty title="Нічого не знайдено">
            За запитом «{search}» клієнтів немає. Пошук працює за імʼям, email
            і номером телефону.
            <div className="u-mt-3">
              <button className="btn ghost small" onClick={resetFilters}>
                Очистити пошук
              </button>
            </div>
          </Empty>
        ) : segment ? (
          <Empty title="У цьому сегменті поки нікого">
            <div className="u-mt-3">
              <button className="btn ghost small" onClick={() => setQuery('segment', '')}>Показати всіх клієнтів</button>
            </div>
          </Empty>
        ) : (
          <Empty title="Клієнтів немає">
            Тут зʼявляться всі, хто запустив бота.
          </Empty>
        )
      ) : (
        <div className="card" style={{ padding: '18px 6px' }}>
          {selected.size > 0 && (
            <div className="customer-bulk" role="region" aria-label="Дії з вибраними клієнтами">
              <span role="status">Вибрано <strong>{selected.size}</strong> з {visibleIds.length} на сторінці</span>
              <button className="btn small danger" disabled={bulkBusy} onClick={() => runBulk('block')}>Заблокувати</button>
              <button className="btn ghost small" disabled={bulkBusy} onClick={() => runBulk('unblock')}>Розблокувати</button>
              {isAdmin() && (
                <span className="customer-bulk-bonus">
                  <input className="input" inputMode="decimal" placeholder="Бонуси" aria-label="Скільки бонусів нарахувати кожному"
                    value={bulkBonus} onChange={(e) => setBulkBonus(e.target.value)} />
                  <button className="btn ghost small" disabled={bulkBusy || !bulkBonus} onClick={() => runBulk('bonus')}>Нарахувати</button>
                </span>
              )}
              <button className="btn ghost small" disabled={bulkBusy} onClick={() => setSelected(new Set())}>Скасувати вибір</button>
            </div>
          )}
          <div className="table-wrap">
            <table>
              <thead>
                <tr>
                  <th className="customer-check">
                    <input type="checkbox" checked={allSelected} onChange={toggleAll} aria-label="Вибрати всіх клієнтів на цій сторінці" />
                  </th>
                  <th>Клієнт</th>
                  <th>Реф. код</th>
                  <SortableTh className="num" label="Замовлень" field="orders" sort={sort} onSort={setSort} fallback="created-desc" />
                  <SortableTh className="num" label="Витрачено" field="spent" sort={sort} onSort={setSort} fallback="created-desc" />
                  <th className="num">Бонуси</th>
                  <SortableTh label="З нами з" field="created" sort={sort} onSort={setSort} fallback="created-desc" />
                  <th />
                </tr>
              </thead>
              <tbody>
                {customers.map((c) => (
                  <tr key={c.id} className={[c.is_blocked ? 'customer-blocked' : '', selected.has(c.id) ? 'is-selected' : ''].filter(Boolean).join(' ') || undefined}>
                    <td className="customer-check">
                      <input type="checkbox" checked={selected.has(c.id)} onChange={() => toggleOne(c.id)} aria-label={`Вибрати ${customerName(c)}`} />
                    </td>
                    <td>
                      <Link className="customer-name-link" to={`/customers/${c.id}`}>{customerName(c)}</Link>
                      {c.google_connected && <StateBadge tone="neutral" className="inline-badge">Google</StateBadge>}
                      {c.is_blocked && <StateBadge tone="danger" className="inline-badge">заблокований</StateBadge>}
                      <div className="faint">{customerSubtitle(c)}</div>
                    </td>
                    <td className="mono">{c.referral_code}</td>
                    <td className="num">{c.orders_count}</td>
                    <td className="num">{money(c.total_spent)}</td>
                    <td className="num">{money(c.bonus_balance)}</td>
                    <td className="faint">{date(c.created_at)}</td>
                    <td>
                      <div className="row">
                        <Link className="btn small" to={`/customers/${c.id}`}>Картка</Link>
                        <button className="btn ghost small" onClick={() => setOrdersFor(c)}>Замовлення</button>
                        <button className="btn ghost small" onClick={() => setBonusFor(c)}>Бонуси</button>
                        <button
                          className={`btn small ${c.is_blocked ? 'ghost' : 'danger'}`}
                          onClick={() => toggleBlock(c)}
                        >
                          {c.is_blocked ? 'Розблокувати' : 'Заблокувати'}
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {bonusFor && (
        <BonusForm
          customer={bonusFor}
          onClose={() => setBonusFor(null)}
          onSaved={(updated) =>
            setCustomers((list) => list.map((c) => (c.id === updated.id ? { ...c, ...updated } : c)))
          }
        />
      )}

      {ordersFor && <CustomerOrders key={ordersFor.id} customer={ordersFor} onClose={() => setOrdersFor(null)} />}
    </>
  )
}
