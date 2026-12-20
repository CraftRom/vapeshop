import { Suspense, lazy, useEffect, useRef, useState } from 'react'
import { Link, useRoute, usePageMeta } from '../router.jsx'
import { accountStore, api, date, favoritesStore, session, uah, useConfig, useLoad, useStore } from '../core.js'
import { Breadcrumbs, Empty, ErrorState, Icon } from '../ui.jsx'
const RatePurchases = lazy(() => import('../growth.jsx').then((m) => ({ default: m.RatePurchases }), () => ({ default: () => null })))

const STATUS = { new: 'Отримано', accepted: 'Підтверджено', paid: 'Оплачено', shipped: 'Відправлено', done: 'Виконано', cancelled: 'Скасовано' }

/** Кнопка Google Identity Services. Скрипт Google вантажиться лише тут. */
function GoogleButton({ clientId, onDone }) {
  const ref = useRef(null)
  const [error, setError] = useState('')
  useEffect(() => {
    if (!clientId) return
    let cancelled = false
    const render = () => {
      if (cancelled || !window.google?.accounts?.id || !ref.current) return
      window.google.accounts.id.initialize({
        client_id: clientId,
        callback: async ({ credential }) => {
          setError('')
          try { await session(); const data = await api('/api/web/auth/google', { method: 'POST', body: { credential } }); accountStore.set(data.account); onDone?.() }
          catch (e) { setError(e.message) }
        },
      })
      window.google.accounts.id.renderButton(ref.current, { theme: 'outline', size: 'large', width: 320, text: 'continue_with', locale: 'uk' })
    }
    if (window.google?.accounts?.id) render()
    else {
      const script = document.createElement('script')
      script.src = 'https://accounts.google.com/gsi/client'
      script.async = true
      script.onload = render
      script.onerror = () => setError('Не вдалося завантажити вхід Google. Перевірте блокувальник реклами.')
      document.head.appendChild(script)
    }
    return () => { cancelled = true }
  }, [clientId])
  if (!clientId) return <p className="notice">Вхід через Google ще не налаштовано. Замовлення можна оформити без реєстрації — статус буде видно в цьому браузері.</p>
  return <div><div ref={ref} className="google-slot" />{error && <p className="error" role="alert">{error}</p>}</div>
}

export function Login() {
  const account = useStore(accountStore)
  const config = useConfig()
  const { go, params } = useRoute()
  usePageMeta('Вхід до кабінету')
  useEffect(() => { session().catch(() => {}) }, [])
  useEffect(() => { if (account.signed_in) go(params.get('next') || '/profile', { replace: true }) }, [account.signed_in])
  return (
    <>
      <Breadcrumbs items={[{ label: 'Вхід / реєстрація' }]} />
      <section className="card login">
        <h1>Особистий кабінет</h1>
        <p className="muted">Один вхід через Google — і замовлення з цього браузера, сайту та привʼязаного Telegram зібрані в одній історії. Пароль не потрібен: доступ відновлюється через ваш Google-акаунт.</p>
        <GoogleButton clientId={config.data?.google_client_id} />
        <ul className="benefits">
          <li>Історія й статуси всіх замовлень</li>
          <li>Збережені дані для швидкого оформлення</li>
          <li>Привʼязка покупок із Telegram-бота й Mini App</li>
        </ul>
        <p className="fine">Входячи, ви погоджуєтесь з <Link to="/terms">правилами сайту</Link> і <Link to="/privacy">політикою конфіденційності</Link>.</p>
      </section>
    </>
  )
}

const TABS = [['overview', 'Огляд'], ['orders', 'Мої замовлення'], ['settings', 'Мої дані']]

export function Profile({ tab = 'overview' }) {
  const account = useStore(accountStore)
  const { go } = useRoute()
  const data = useLoad(() => session().then(() => (accountStore.get().has_session ? api('/api/web/profile') : null)), [account.signed_in])
  usePageMeta('Особистий кабінет')
  if (data.error && data.error.status !== 401) return <ErrorState error={data.error} onRetry={data.reload} />
  const guest = !data.loading && (!data.data || data.error?.status === 401)
  async function logout() {
    await api('/api/web/auth/logout', { method: 'POST' }).catch(() => {})
    accountStore.set({ signed_in: false }); await session(true).catch(() => {}); go('/')
  }
  return (
    <>
      <Breadcrumbs items={[{ label: 'Особистий кабінет', to: '/profile' }, ...(tab !== 'overview' ? [{ label: TABS.find(([k]) => k === tab)?.[1] }] : [])]} />
      <h1>Особистий кабінет</h1>
      <div className="profile-layout">
        <nav className="card side-nav" aria-label="Розділи кабінету">
          {TABS.map(([key, label]) => <Link key={key} to={key === 'overview' ? '/profile' : `/profile/${key}`} aria-current={tab === key ? 'page' : undefined}>{label}<Icon name="chevron" size={16} /></Link>)}
          <Link to="/favorites">Обране<Icon name="chevron" size={16} /></Link>
          {account.has_session && <button type="button" className="link-btn" onClick={logout}>Вийти</button>}
        </nav>
        <div className="profile-main">
          {data.loading ? <div className="card"><div className="sk line" /><div className="sk line short" /></div>
            : guest ? <GuestPanel />
            : tab === 'orders' ? <><Suspense fallback={null}><RatePurchases /></Suspense><OrdersTab /></>
            : tab === 'settings' ? <SettingsTab profile={data.data} onChange={data.reload} />
            : <Overview profile={data.data} />}
        </div>
      </div>
    </>
  )
}

function GuestPanel() {
  return (
    <section className="card">
      <h2>Вітаємо!</h2>
      <p className="muted">Ви ще не оформлювали замовлень у цьому браузері. Увійдіть через Google, щоб бачити історію на будь-якому пристрої.</p>
      <div className="hero-actions"><Link className="btn primary" to="/login">Увійти</Link><Link className="btn" to="/catalog">До каталогу</Link></div>
    </section>
  )
}

function Overview({ profile }) {
  const favorites = useStore(favoritesStore)
  const a = profile.account
  const last = profile.recent_orders?.[0]
  const d = profile.delivery || {}
  return (
    <>
      <section className="card">
        <h2>Вітаємо{a.name ? `, ${a.name}` : ''}</h2>
        <p className="muted">{a.signed_in ? [a.email, a.telegram_linked && 'Telegram привʼязано'].filter(Boolean).join(' · ') : 'Гостьовий профіль цього браузера. Увійдіть через Google, щоб зберегти історію.'}</p>
        {!a.signed_in && <Link className="btn primary" to="/login">Увійти через Google</Link>}
      </section>
      <Suspense fallback={null}><RatePurchases /></Suspense>
      <section className="card rows">
        <Link to={last ? `/order/${last.id}` : '/profile/orders'} className="row-link"><span>Останнє замовлення{last && <span className="muted"> · №{last.id} · {STATUS[last.status] || last.status_label} · {uah(last.total)}</span>}</span><Icon name="chevron" size={16} /></Link>
        <Link to="/profile/orders" className="row-link"><span>Усі замовлення <span className="muted">· {profile.orders_count}</span></span><Icon name="chevron" size={16} /></Link>
        <Link to="/profile/settings" className="row-link"><span>Адреса отримання{d.city && <span className="muted"> · {[d.city, d.address].filter(Boolean).join(', ')}</span>}</span><Icon name="chevron" size={16} /></Link>
        <Link to="/favorites" className="row-link"><span>Обране <span className="muted">· {favorites.length}</span></span><Icon name="chevron" size={16} /></Link>
      </section>
    </>
  )
}

const FILTERS = [['', 'Усі'], ['active', 'Активні'], ['done', 'Виконані'], ['cancelled', 'Скасовані']]

function OrdersTab() {
  const [filter, setFilter] = useState('')
  const [pages, setPages] = useState(1)
  const list = useLoad(() => api(`/api/web/orders?limit=${20 * pages}`), [pages])
  if (list.error) return <ErrorState error={list.error} onRetry={list.reload} />
  const items = (list.data?.items || []).filter((o) => !filter || (filter === 'active' ? !['done', 'cancelled'].includes(o.status) : o.status === filter))
  return (
    <section className="card">
      <h2>Історія замовлень</h2>
      <div className="chips" role="group" aria-label="Фільтр статусу">{FILTERS.map(([key, label]) => <button key={key} type="button" className="chip" aria-pressed={filter === key} onClick={() => setFilter(key)}>{label}</button>)}</div>
      {!list.data ? <div className="sk line" /> : items.length === 0 ? <p className="muted">Замовлень із таким статусом немає.</p> : (
        <ul className="orders">
          {items.map((o) => (
            <li key={o.id}>
              <Link to={`/order/${o.id}`} className="order-row">
                <span><strong>№{o.id}</strong> <span className="muted">{date(o.created_at)}</span></span>
                <span className={`status s-${o.status}`}>{o.status_label || STATUS[o.status]}</span>
                <span className="muted">{(o.items || []).map((i) => `${i.name} × ${i.qty}`).join(', ')}</span>
                <strong>{uah(o.total)}{o.shipping_promotion && <small> · Доставка 0 грн</small>}</strong>
              </Link>
            </li>
          ))}
        </ul>
      )}
      {list.data?.has_more && <button className="btn" onClick={() => setPages(pages + 1)}>Показати ще</button>}
    </section>
  )
}

function SettingsTab({ profile, onChange }) {
  const a = profile.account
  const [name, setName] = useState(a.name || '')
  const [code, setCode] = useState('')
  const [message, setMessage] = useState({})
  async function saveName(event) {
    event.preventDefault()
    try { const r = await api('/api/web/profile', { method: 'PATCH', body: { display_name: name } }); accountStore.set(r.account); setMessage({ name: 'Збережено' }); onChange() }
    catch (e) { setMessage({ nameError: e.message }) }
  }
  async function link(event) {
    event.preventDefault()
    try { const r = await api('/api/web/profile/link-code', { method: 'POST', body: { code: code.trim() } }); setMessage({ link: r.note || 'Telegram привʼязано' }); setCode(''); onChange() }
    catch (e) { setMessage({ linkError: e.message }) }
  }
  const d = profile.delivery || {}
  return (
    <>
      <section className="card form">
        <h2>Мої дані</h2>
        {a.signed_in ? (
          <form onSubmit={saveName}>
            <div className="field"><label htmlFor="display_name">Імʼя в кабінеті</label><input id="display_name" value={name} onChange={(e) => setName(e.target.value)} minLength={2} maxLength={100} /></div>
            <p className="fine">Пошта: {a.email}</p>
            <button className="btn" type="submit">Зберегти</button>
            {message.name && <p className="ok" role="status">{message.name}</p>}
            {message.nameError && <p className="error" role="alert">{message.nameError}</p>}
          </form>
        ) : <p className="muted">Редагування профілю доступне після <Link to="/login">входу через Google</Link>.</p>}
      </section>
      <section className="card">
        <h2>Адреса отримання</h2>
        {d.city ? <p>{[d.contact_surname, d.contact_name].filter(Boolean).join(' ')} · {d.contact_phone}<br />{[d.city, d.address].filter(Boolean).join(', ')}</p> : <p className="muted">Зʼявиться після першого замовлення й підставлятиметься автоматично.</p>}
      </section>
      <section className="card form">
        <h2>Telegram</h2>
        {a.telegram_linked ? <p className="ok">Telegram-профіль привʼязано: покупки з бота й Mini App у вашій історії.</p> : a.signed_in ? (
          <form onSubmit={link}>
            <p className="muted">Відкрийте Mini App магазину → Профіль → «Код для сайту» і вставте код тут.</p>
            <div className="field"><label htmlFor="link_code">Код із Mini App</label><input id="link_code" value={code} onChange={(e) => setCode(e.target.value)} autoComplete="one-time-code" pattern="[A-Za-z0-9_-]{18,40}" /></div>
            <button className="btn" type="submit" disabled={code.trim().length < 18}>Привʼязати</button>
            {message.link && <p className="ok" role="status">{message.link}</p>}
            {message.linkError && <p className="error" role="alert">{message.linkError}</p>}
          </form>
        ) : <p className="muted">Привʼязка доступна після входу через Google.</p>}
      </section>
      <section className="card">
        <h2>Безпека</h2>
        <p className="muted">Вхід захищає ваш Google-акаунт. Сесія діє 30 днів у цьому браузері; кнопка «Вийти» завершує її одразу.</p>
      </section>
    </>
  )
}

export { Empty }
