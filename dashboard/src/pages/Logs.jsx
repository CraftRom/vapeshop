import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api'
import { useFilters } from '../components/useFilters'
import { useVisiblePolling } from '../components/useVisiblePolling'
import { StateBadge } from '../components/StateBadge'
import { HelpLink } from '../components/page'
import LogsAlerts from './LogsAlerts'

// Файли сервісів — для тих, хто розбирається саме з процесом. Основний
// спосіб дивитися на журнал тепер розділи: «що з сайтом», а не «що в api.log».
const SERVICE_LABEL = {
  security: 'security.log — безпека',
  storefront: 'storefront.log — телефони клієнтів',
  api: 'api.log — API',
  bot: 'bot.log — бот',
  scheduler: 'scheduler.log — планувальник',
  maintenance: 'maintenance.log — копії',
}

const STOREFRONT_EVENT_LABELS = {
  'storefront.launch': 'Запуск вітрини',
  'storefront.open.ok': 'Вітрина відкрилась',
  'storefront.open.failed': 'Не вдалося відкрити вітрину',
  'storefront.telegram.initdata_missing': 'Telegram не передав initData',
  'storefront.telegram.initdata_recovered': 'Telegram initData відновлено',
  'storefront.host.legacy_redirect': 'Застарілий www → канонічний домен',
  'storefront.api.retry': 'Повтор безпечного GET-запиту',
  'storefront.api.network_error': 'Мережева помилка API',
  'storefront.api.http_error': 'API повернув помилку',
  'storefront.runtime.error': 'JavaScript помилка вітрини',
  'storefront.runtime.external_error': 'Помилка стороннього скрипта без деталей',
  'storefront.runtime.unhandled_rejection': 'Необроблена Promise-помилка',
  'storefront.network.offline': 'Пристрій втратив мережу',
  'storefront.network.online': 'Мережа відновилась',
  'storefront.photo.failed': 'Не завантажилось фото товару',
  'storefront.photo.render_failed': 'Браузер не показав фото товару',
  'alerts.sent': 'Сповіщення надіслано',
  'alerts.failed': 'Сповіщення не доставлено',
  'alerts.test': 'Пробне сповіщення',
  'alerts.rules.updated': 'Змінено правила сповіщень',
}

const LEVEL_CHIP = {
  debug: '',
  info: '',
  warning: 'warn',
  error: 'bad',
  critical: 'bad',
}

const LEVEL_LABELS = {
  debug: 'Налагодження',
  info: 'Інформація',
  warning: 'Попередження',
  error: 'Помилки',
  critical: 'Критичні',
}

/** Час поруч із сусідніми записами: мілісекунди важливі, рік — ні. */
function shortTime(value) {
  if (!value) return ''
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return value
  return d.toLocaleTimeString('uk-UA', { hour12: false }) +
    '.' + String(d.getMilliseconds()).padStart(3, '0')
}

function shortDate(value) {
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return ''
  return d.toLocaleDateString('uk-UA', { day: '2-digit', month: '2-digit' })
}

function fullDate(value) {
  if (!value) return ''
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? value : d.toLocaleString('uk-UA')
}

/** «5 хв тому» — для останньої помилки на картці розділу. */
function ago(value) {
  const d = new Date(value)
  if (Number.isNaN(d.getTime())) return ''
  const minutes = Math.max(0, Math.round((Date.now() - d.getTime()) / 60000))
  if (minutes < 1) return 'щойно'
  if (minutes < 60) return `${minutes} хв тому`
  const hours = Math.round(minutes / 60)
  return hours < 24 ? `${hours} год тому` : fullDate(value)
}

/** Поля, які показуємо в рядку. Решта — у розгортці. */
// Країна поруч з адресою навмисно: магазин возить лише по Україні, і
// звернення з-за кордону саме по собі варте другого погляду.
const SUMMARY_FIELDS = ['method', 'path', 'status', 'durationMs', 'ip', 'country']

// Підписи полів. Голе «durationMs» чи «actorRole» читає той, хто писав
// код; журнал же відкривають саме тоді, коли треба швидко зрозуміти чуже.
const FIELD_LABELS = {
  actor: 'Хто', login: 'Логін', ip: 'Адреса', role: 'Роль',
  country: 'Країна', section: 'Розділ', service: 'Сервіс', logger: 'Логер',
  path: 'Шлях', method: 'Метод', status: 'Відповідь',
  durationMs: 'Тривалість, мс', requestId: 'Запит',
  reason: 'Причина', detail: 'Що це означає', severity: 'Критичність',
  userAgent: 'Застосунок', referer: 'Звідки', event: 'Код події',
  actorRole: 'Роль того, хто діяв', query: 'Параметри',
  clientSession: 'Сесія вітрини', appVersion: 'Версія вітрини',
  sdk: 'Telegram SDK', initData: 'Є initData', initDataLength: 'Довжина initData',
  initDataSource: 'Джерело initData', telegramVersion: 'Версія Telegram SDK',
  platform: 'Платформа Telegram', launchParams: 'Параметри запуску',
  origin: 'Origin вітрини', referrerOrigin: 'Origin переходу',
  online: 'Мережа доступна', visibility: 'Стан вкладки',
  errorName: 'Тип помилки', error: 'Трейсбек', alertSection: 'Розділ сповіщення',
}

// «error» had no style, so security alarms looked neutral.
const SEVERITY_CHIP = { alarm: 'bad', notice: 'warn', info: '' }

// Групи подій безпеки. Сервер зіставляє фільтр і за префіксом, тож
// «security.login» знаходить і вдалі входи, і невдалі, і блокування.
const SECURITY_GROUPS = [
  { prefix: 'security.login', title: 'Входи в панель' },
  { prefix: 'security.token', title: 'Перепустки' },
  { prefix: 'security.access', title: 'Спроби без прав' },
  { prefix: 'security.webhook', title: 'Вебхук бота' },
  { prefix: 'security.initdata', title: 'Підписи вітрини' },
  { prefix: 'security.operator', title: 'Менеджери' },
  { prefix: 'security.settings', title: 'Налаштування' },
  { prefix: 'security.backup', title: 'Резервні копії' },
]

const SEVERITY_LABELS = {
  info: 'Довідково',
  notice: 'Варте уваги',
  alarm: 'Тривога',
}

/** Байти людською мовою. */
function mb(bytes) {
  const value = Number(bytes || 0)
  if (value < 1024) return `${value} Б`
  if (value < 1024 * 1024) return `${Math.round(value / 1024)} КБ`
  return `${(value / (1024 * 1024)).toFixed(1)} МБ`
}

/** Погодинний ряд попереджень і помилок — щоб видно було, коли почалось. */
function Sparkline({ values = [] }) {
  const max = Math.max(1, ...values)
  if (!values.length) return null
  return (
    <svg className="logs-spark" viewBox={`0 0 ${values.length * 4} 20`}
         preserveAspectRatio="none" aria-hidden="true">
      {values.map((v, i) => (
        <rect key={i} x={i * 4} width="3" y={20 - (v ? Math.max(2, (v / max) * 20) : 1)}
              height={v ? Math.max(2, (v / max) * 20) : 1}
              className={v ? 'on' : 'off'} />
      ))}
    </svg>
  )
}

/** «1 помилка, 3 помилки, 5 помилок» — числа з правильним відмінком. */
function plural(n, one, few, many) {
  const value = Math.abs(Number(n) || 0)
  const tail = value % 100
  if (tail >= 11 && tail <= 14) return `${value} ${many}`
  if (value % 10 === 1) return `${value} ${one}`
  if (value % 10 >= 2 && value % 10 <= 4) return `${value} ${few}`
  return `${value} ${many}`
}

function SectionCard({ item, active, onPick }) {
  const stats = item.stats || {}
  const tone = stats.errors ? 'bad' : stats.warnings ? 'warn' : 'ok'
  return (
    <button type="button" className={`logs-section ${active ? 'active' : ''}`}
            data-tone={tone} onClick={() => onPick(item.id)} aria-pressed={active}>
      <span className="logs-section-head">
        <b>{item.title}</b>
        {item.alert && (
          <span className="faint" title={item.alert.enabled
            ? `Сповіщення в Telegram від «${item.alert.level}»`
            : 'Сповіщення в Telegram вимкнено'}>
            {item.alert.enabled ? '🔔' : '🔕'}
          </span>
        )}
      </span>
      <span className="logs-section-counts">
        <span className={stats.errors ? 'bad' : 'faint'}>{plural(stats.errors, 'помилка', 'помилки', 'помилок')}</span>
        <span className={stats.warnings ? 'warn' : 'faint'}>{plural(stats.warnings, 'попередження', 'попередження', 'попереджень')}</span>
        <span className="faint">{plural(stats.total, 'запис', 'записи', 'записів')}</span>
      </span>
      <Sparkline values={stats.hourly} />
      <span className="logs-section-last faint">
        {stats.lastError
          ? <>Остання помилка {ago(stats.lastError.time)}: {stats.lastError.message}</>
          : item.description}
      </span>
    </button>
  )
}

function Record({ record, sections, onFilter }) {
  const [open, setOpen] = useState(false)
  const [copied, setCopied] = useState(false)
  // Для подій безпеки показуємо їхню критичність, а не рівень журналу:
  // невдалий вхід пишеться як info, але за змістом це не «довідково».
  const severity = record.severity
  const chip = severity
    ? (SEVERITY_CHIP[severity] ?? '')
    : (LEVEL_CHIP[record.level] ?? '')
  const badge = severity
    ? ({ alarm: 'тривога', notice: 'увага', info: 'довідка' }[severity] || severity)
    : record.level

  const extras = Object.entries(record).filter(
    ([key]) => !['time', 'level', 'message'].includes(key),
  )
  const summary = SUMMARY_FIELDS.filter((f) => record[f] !== undefined && record[f] !== '')
    .map((f) => `${record[f]}`).join(' · ')

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(JSON.stringify(record, null, 2))
      setCopied(true)
      setTimeout(() => setCopied(false), 1500)
    } catch {
      setCopied(false)
    }
  }

  return (
    <li className={`logs-row level-${record.level || 'info'} ${open ? 'open' : ''}`}>
      <button type="button" className="logs-row-main" onClick={() => setOpen((v) => !v)}
              aria-expanded={open} title={fullDate(record.time)}>
        <span className="logs-time">
          <span>{shortTime(record.time)}</span>
          <span className="faint">{shortDate(record.time)}</span>
        </span>
        <span className="logs-badges">
          <StateBadge tone={chip}>{badge}</StateBadge>
          {record.section && (
            <span className="logs-tag">{sections[record.section] || record.section}</span>
          )}
        </span>
        <span className="logs-message">
          <span>{record.message}</span>
          {/* Для подій безпеки другим рядком — пояснення, а не код. */}
          {record.detail
            ? <span className="faint">{record.detail}</span>
            : record.event && <span className="faint">{record.event}</span>}
          {summary && <span className="faint logs-summary">{summary}</span>}
        </span>
      </button>
      {open && (
        <div className="logs-details">
          <div className="logs-detail-actions">
            <button type="button" className="btn ghost small" onClick={copy}>
              {copied ? 'Скопійовано' : 'Копіювати JSON'}
            </button>
            {record.requestId && (
              <button type="button" className="btn ghost small"
                      onClick={() => onFilter({ requestId: record.requestId })}>
                Увесь запит
              </button>
            )}
            {record.event && (
              <button type="button" className="btn ghost small"
                      onClick={() => onFilter({ event: record.event })}>
                Лише ця подія
              </button>
            )}
          </div>
          {/* Повний запис як є: саме він потрібен, коли фільтри вже
              звузили вибірку до кількох рядків. */}
          <dl className="logs-fields">
            {extras.map(([key, value]) => (
              <div key={key} className={key === 'error' ? 'wide' : ''}>
                <dt>{FIELD_LABELS[key] || key}</dt>
                <dd>{typeof value === 'string' ? value : JSON.stringify(value)}</dd>
              </div>
            ))}
          </dl>
        </div>
      )}
    </li>
  )
}

const DEFAULTS = {
  section: 'all', service: '', level: '', event: '', search: '',
  severity: '', limit: 200, since: '', until: '', requestId: '', view: 'records',
}

export default function Logs() {
  // Відбір живе в адресі: розбір інциденту — це десятки уточнень, і
  // посиланням на конкретну вибірку зручно ділитися.
  const [filters, setFilter] = useFilters(DEFAULTS)
  const {
    section, service, level, event, search, severity, limit, since, until,
    requestId, view,
  } = filters
  // Звідки читаємо: розділ або, для розбору процесу, файл сервісу.
  const source = service ? `file:${service}` : section
  const isSecurity = service === 'security' || (!service && section === 'security')
  const [auto, setAuto] = useState(false)

  const [meta, setMeta] = useState(null)
  const [overview, setOverview] = useState(null)
  const [events, setEvents] = useState([])
  const [catalog, setCatalog] = useState([])
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [downloading, setDownloading] = useState('')

  const query = useMemo(() => ({
    section, service, level, event, search, severity, limit, since, until, requestId,
  }), [section, service, level, event, search, severity, limit, since, until, requestId])

  const load = useCallback(async () => {
    setBusy(true)
    setError('')
    try {
      setData(await api.logs.read(query))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }, [query])

  const loadOverview = useCallback(() => {
    api.logs.sections().then(setOverview).catch(() => setOverview(null))
  }, [])

  useEffect(() => {
    api.logs.services().then(setMeta).catch((err) => setError(err.message))
    loadOverview()
  }, [loadOverview])

  const previousSource = useRef(null)

  useEffect(() => {
    api.logs.events({ section, service })
      .then((r) => {
        setEvents(r.events || [])
        // Для безпеки — увесь каталог: подію, якої ще не було, інакше
        // неможливо ані знайти, ані дізнатися, що система її помічає.
        setCatalog(r.catalog || [])
      })
      .catch(() => { setEvents([]); setCatalog([]) })

    // Скидаємо відбір лише при справжній зміні джерела. На першому
    // рендері ефект теж виконується — і без перевірки стирав би фільтри
    // з відкритого посилання.
    if (previousSource.current !== null && previousSource.current !== source) {
      setFilter({ event: '', severity: '' })
    }
    previousSource.current = source
  }, [source]) // eslint-disable-line react-hooks/exhaustive-deps

  const titles = useMemo(() => {
    const map = {}
    for (const item of catalog) map[item.event] = item
    for (const item of events) if (item.title) map[item.event] = item
    return map
  }, [catalog, events])

  const label = (code) => titles[code]?.title || STOREFRONT_EVENT_LABELS[code] || code

  const sectionTitles = useMemo(() => {
    const map = {}
    for (const item of overview?.sections || meta?.sections || []) map[item.id] = item.title
    return map
  }, [overview, meta])

  useEffect(() => { if (view === 'records') load() }, [load, view])

  // Десять секунд: частіше немає сенсу, журнал читають очима. У
  // прихованій вкладці автоперегляд не читає журнал узагалі.
  const refresh = useCallback(() => { load(); loadOverview() }, [load, loadOverview])
  useVisiblePolling(refresh, 10000, { enabled: auto && view === 'records' })

  const pickSection = (id) => setFilter({ section: id, service: '', view: 'records' })
  const resetFilters = () => setFilter({
    level: '', event: '', search: '', severity: '', since: '', until: '', requestId: '',
  })
  const filtered = Boolean(level || event || search || severity || since || until || requestId)

  const save = async (kind, action) => {
    setDownloading(kind)
    setError('')
    try {
      await action()
    } catch (err) {
      setError(err.message)
    } finally {
      setDownloading('')
    }
  }

  const usage = meta?.usage
  const usedShare = usage?.budgetBytes ? Math.min(100, (usage.totalBytes / usage.budgetBytes) * 100) : 0
  const sourceTitle = service
    ? (SERVICE_LABEL[service] || service)
    : section === 'all' ? 'Усі розділи' : (sectionTitles[section] || section)

  return (
    <div className="logs-page">
      <header className="logs-header">
        <div>
          <h1>Журнал</h1>
          <p className="faint u-m-0">
            Журнал за розділами: вітрина, панель, бот, інтеграції, фонові задачі.
            Помилки йдуть у Telegram за правилами на вкладці «Сповіщення». <HelpLink topic="logs" />
          </p>
        </div>
        {/* Скільки місця журнали займають і скільки їм відведено. Друге
            важливіше: воно каже, що диск не заповниться. Розмір — разом
            із прокрученими файлами. */}
        {usage && (
          <div className="logs-usage" title={`Файл прокручується на ${mb(usage.maxBytesPerFile)}, зберігається ${usage.backupCount} попередніх`}>
            <span className="faint">
              Журнали займають <b>{mb(usage.totalBytes)}</b> з {mb(usage.budgetBytes)} відведених
            </span>
            <span className="logs-meter"><span style={{ width: `${usedShare}%` }} /></span>
            <span className="faint">
              Файл прокручується на {mb(usage.maxBytesPerFile)},
              зберігається {usage.backupCount} попередніх — понад цю межу журнали не виростуть.
            </span>
          </div>
        )}
      </header>

      <nav className="logs-tabs" aria-label="Вкладки журналу">
        <button type="button" className={view === 'records' ? 'active' : ''}
                onClick={() => setFilter('view', 'records')}>Записи</button>
        <button type="button" className={view === 'alerts' ? 'active' : ''}
                onClick={() => setFilter('view', 'alerts')}>Сповіщення в Telegram</button>
      </nav>

      {error && <div className="card error u-mb-4">{error}</div>}

      {view === 'alerts' ? (
        <LogsAlerts onChanged={loadOverview} />
      ) : (
        <>
          <section className="logs-sections" aria-label="Розділи журналу">
            <button type="button"
                    className={`logs-section all ${!service && section === 'all' ? 'active' : ''}`}
                    onClick={() => pickSection('all')} aria-pressed={!service && section === 'all'}>
              <span className="logs-section-head"><b>Усі розділи</b></span>
              <span className="logs-section-last faint">
                Одна стрічка з усіх журналів, від нових до старих.
                {overview?.scanLimited && ' Зведення неповне: журнал більший за бюджет читання.'}
              </span>
            </button>
            {(overview?.sections || meta?.sections || []).map((item) => (
              <SectionCard key={item.id} item={item}
                           active={!service && section === item.id} onPick={pickSection} />
            ))}
          </section>

          <div className="card logs-toolbar">
            <div className="logs-filters">
              <label>
                <span className="faint">Рівень і вище</span>
                <select className="input" value={level} onChange={(e) => setFilter('level', e.target.value)}>
                  <option value="">Усі</option>
                  {(meta?.levels || Object.keys(LEVEL_LABELS)).map((l) => (
                    <option key={l} value={l}>{LEVEL_LABELS[l] || l}</option>
                  ))}
                </select>
              </label>

              {isSecurity && (
                <label>
                  <span className="faint">Критичність і вище</span>
                  <select className="input" value={severity}
                          onChange={(e) => setFilter('severity', e.target.value)}>
                    <option value="">Усі</option>
                    {Object.entries(SEVERITY_LABELS).map(([key, text]) => (
                      <option key={key} value={key}>{text}</option>
                    ))}
                  </select>
                </label>
              )}

              <label>
                <span className="faint">Подія</span>
                <select className="input" value={event} onChange={(e) => setFilter('event', e.target.value)}>
                  <option value="">Усі</option>
                  {isSecurity && SECURITY_GROUPS.map((g) => (
                    <option key={g.prefix} value={g.prefix}>{g.title} — усе</option>
                  ))}
                  {event && !events.some((e) => e.event === event)
                    && !SECURITY_GROUPS.some((g) => g.prefix === event) && (
                    <option value={event}>{label(event)}</option>
                  )}
                  {events.map((e) => (
                    <option key={e.event} value={e.event}>{label(e.event)} ({e.count})</option>
                  ))}
                  {catalog
                    .filter((c) => !events.some((e) => e.event === c.event))
                    .map((c) => (
                      <option key={c.event} value={c.event}>{c.title} (0)</option>
                    ))}
                </select>
              </label>

              <label className="logs-search">
                <span className="faint">Пошук у будь-якому полі</span>
                <input className="input" value={search} placeholder="IP, шлях, логін, текст помилки…"
                       onChange={(e) => setFilter('search', e.target.value)}
                       onKeyDown={(e) => e.key === 'Enter' && load()} />
              </label>

              <label>
                <span className="faint">Від дати</span>
                <input className="input" type="date" value={since}
                       onChange={(e) => setFilter('since', e.target.value)} />
              </label>

              <label>
                <span className="faint">До дати включно</span>
                <input className="input" type="date" value={until}
                       onChange={(e) => setFilter('until', e.target.value)} />
              </label>

              <label>
                <span className="faint">Запит (requestId)</span>
                <input className="input" value={requestId} placeholder="—"
                       onChange={(e) => setFilter('requestId', e.target.value.trim())} />
              </label>

              <label>
                <span className="faint">Скільки записів</span>
                <select className="input" value={limit}
                        onChange={(e) => setFilter('limit', Number(e.target.value))}>
                  {[100, 200, 500, 1000, 2000].map((n) => <option key={n} value={n}>{n}</option>)}
                </select>
              </label>

              <label>
                <span className="faint">Файл сервісу</span>
                <select className="input" value={service}
                        onChange={(e) => setFilter('service', e.target.value)}>
                  <option value="">— за розділом —</option>
                  {(meta?.services || []).map((s) => {
                    const name = typeof s === 'string' ? s : s.service
                    return (
                      <option key={name} value={name}>
                        {SERVICE_LABEL[name] || name}{s.exists === false ? ' — порожньо' : ''}
                      </option>
                    )
                  })}
                </select>
              </label>
            </div>

            <div className="logs-actions">
              <button className="btn" onClick={refresh} disabled={busy}>
                {busy ? 'Читаю…' : 'Оновити'}
              </button>
              {filtered && (
                <button className="btn ghost" onClick={resetFilters}>Скинути відбір</button>
              )}
              <label className="logs-auto">
                <input type="checkbox" checked={auto} onChange={(e) => setAuto(e.target.checked)} />
                <span className="faint">наживо, кожні 10 с</span>
              </label>
              <span className="logs-spacer" />
              <button
                className="btn ghost"
                disabled={Boolean(downloading)}
                onClick={() => save('shown', () => api.logs
                  .download({ ...query, limit, full: false }))}
                title="Ті самі фільтри й та сама кількість, що на екрані"
              >
                {downloading === 'shown' ? 'Готую…' : 'Скачати показане'}
              </button>
              <button
                className="btn ghost"
                disabled={Boolean(downloading)}
                onClick={() => save('full', () => api.logs
                  .download({ section, service, full: true }))}
                title={service
                  ? 'Файл сервісу цілком, разом із прокрученими копіями'
                  : 'Увесь розділ з усіх файлів, у хронологічному порядку'}
              >
                {downloading === 'full' ? 'Готую…' : service ? 'Увесь файл' : 'Увесь розділ'}
              </button>
              <button
                className="btn ghost small"
                disabled={Boolean(downloading)}
                onClick={() => save('zip', () => api.logs.archive(service || section))}
                title="Сирі файли журналу (поточні й прокручені) архівом .zip"
              >
                {downloading === 'zip' ? 'Пакую…' : 'Файли .zip'}
              </button>
            </div>
          </div>

          <div className="card">
            {data && (
              <p className="faint u-mt-0">
                <b>{sourceTitle}</b> · показано {data.returned} із {data.scanned} переглянутих
                {data.truncated && ' — є ще, звузьте відбір або підніміть ліміт'}
                {data.scanLimited && ' · журнал більший за бюджет одного читання — уточніть дати'}
              </p>
            )}

            {data && data.records.length === 0 && (
              <div>
                <p className="faint">
                  {filtered ? 'Нічого не знайдено за цим відбором. ' : 'Порожньо. '}
                  Чому саме — видно нижче.
                  {filtered && (
                    <button className="btn ghost small logs-inline-btn" onClick={resetFilters}>
                      Скинути відбір
                    </button>
                  )}
                </p>
                {data.diagnostics && (
                  <ul className="faint logs-diagnostics">
                    <li>
                      Каталог журналу:{' '}
                      {data.diagnostics.logDir
                        ? <code>{data.diagnostics.logDir}</code>
                        : <b>не задано LOG_DIR — записи йдуть лише в docker logs</b>}
                    </li>
                    <li>
                      Файли: {(data.diagnostics.files || [data.diagnostics.file]).length
                        ? (data.diagnostics.files || [data.diagnostics.file]).map((f) => (
                          <code key={f} className="logs-file">{f.split('/').pop()}</code>))
                        : '— жодного'}
                      {data.diagnostics.exists
                        ? ` — ${mb(data.diagnostics.totalBytes ?? data.diagnostics.sizeBytes)}, `
                          + `${data.diagnostics.linesInTail} рядків прочитано`
                        : ''}
                    </li>
                    <li>
                      {data.diagnostics.exists && data.diagnostics.linesInTail > 0
                        ? 'Файли читаються — отже, записи відсіює відбір. Спробуйте скинути дати й рівень.'
                        : 'Файлів немає або вони порожні. Перевірте LOG_DIR у .env і те, що том змонтований у контейнер.'}
                    </li>
                  </ul>
                )}
              </div>
            )}

            {data && data.records.length > 0 && (
              <ul className="logs-list">
                {data.records.map((r, i) => (
                  <Record key={`${r.time}-${i}`} record={r} sections={sectionTitles}
                          onFilter={(update) => setFilter(update)} />
                ))}
              </ul>
            )}
          </div>

          {meta && !meta.logDir && (
            <div className="card u-mt-3">
              <p className="faint u-m-0">
                Файлове логування вимкнено: не задано <code>LOG_DIR</code>.
                Записи йдуть лише в <code>docker compose logs</code>.
              </p>
            </div>
          )}
        </>
      )}
    </div>
  )
}
