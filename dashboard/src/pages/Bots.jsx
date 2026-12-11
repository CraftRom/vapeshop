import { useCallback, useEffect, useState } from 'react'
import { api } from '../api'
import { Field, Modal } from '../components/ui'
import { PageHeader, SectionCard } from '../components/page'
import { StateBadge } from '../components/StateBadge'

function when(value) {
  if (!value) return ''
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString('uk-UA')
}

function money(value) {
  return `${Number(value || 0).toLocaleString('uk-UA', { maximumFractionDigits: 2 })} грн`
}

function Stats({ item }) {
  return (
    <dl className="bots-stats">
      <div><dt>Клієнтів</dt><dd>{item.users}</dd></div>
      <div><dt>Замовлень</dt><dd>{item.orders}</dd></div>
      <div><dt>Виручка</dt><dd>{money(item.revenue)}</dd></div>
    </dl>
  )
}

function Links({ item }) {
  if (!item.chatLink) return null
  return (
    <p className="bots-links u-m-0">
      <a href={item.chatLink} target="_blank" rel="noreferrer">@{item.username}</a>
      {item.appLink && <a href={item.appLink} target="_blank" rel="noreferrer">Mini App</a>}
    </p>
  )
}

/** Додавання бота: токен із BotFather, необовʼязкові назва й Mini App. */
function AddBot({ onDone, onClose }) {
  const [token, setToken] = useState('')
  const [title, setTitle] = useState('')
  const [shortName, setShortName] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const submit = async (event) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      onDone(await api.bots.add({ token: token.trim(), title: title.trim(), miniappShortName: shortName.trim() }))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title="Новий бот" onClose={onClose}>
      <form onSubmit={submit} className="bots-form">
        <Field label="Токен від BotFather" hint="Після збереження токен зашифровано й у панелі більше не показується.">
          <input className="input" value={token} onChange={(e) => setToken(e.target.value)}
                 autoComplete="off" spellCheck={false} required placeholder="123456789:AA…" />
        </Field>
        <Field label="Назва магазину в цьому боті"
               hint="Так бот вітає клієнтів і так підписаний його Mini App. Порожньо — імʼя бота з Telegram.">
          <input className="input" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={128} />
        </Field>
        <Field label="Коротка назва Mini App"
               hint="Якщо в BotFather створено Mini App (t.me/бот/назва). Порожньо — головний Mini App бота.">
          <input className="input" value={shortName} onChange={(e) => setShortName(e.target.value)} maxLength={30} />
        </Field>
        {error && <p className="error">{error}</p>}
        <footer>
          <button type="button" className="btn ghost" onClick={onClose}>Скасувати</button>
          <button className="btn" disabled={busy || !token.trim()}>{busy ? 'Перевіряю…' : 'Додати'}</button>
        </footer>
      </form>
    </Modal>
  )
}

function EditBot({ item, onDone, onClose }) {
  const [title, setTitle] = useState(item.title || '')
  const [shortName, setShortName] = useState(item.miniappShortName || '')
  const [token, setToken] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  const submit = async (event) => {
    event.preventDefault()
    setBusy(true)
    setError('')
    const patch = { title: title.trim(), miniappShortName: shortName.trim() }
    if (token.trim()) patch.token = token.trim()
    try {
      onDone(await api.bots.update(item.id, patch))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title={`@${item.username}`} onClose={onClose}>
      <form onSubmit={submit} className="bots-form">
        <Field label="Назва магазину в цьому боті"
               hint="Так бот вітає клієнтів і так підписаний його Mini App. Порожньо — назва з налаштувань магазину.">
          <input className="input" value={title} onChange={(e) => setTitle(e.target.value)} maxLength={128} />
        </Field>
        <Field label="Коротка назва Mini App" hint="Порожньо — головний Mini App бота.">
          <input className="input" value={shortName} onChange={(e) => setShortName(e.target.value)} maxLength={30} />
        </Field>
        <Field label="Новий токен" hint="Лише якщо токен перевипустили в BotFather. Бот має бути той самий.">
          <input className="input" value={token} onChange={(e) => setToken(e.target.value)}
                 autoComplete="off" spellCheck={false} />
        </Field>
        {error && <p className="error">{error}</p>}
        <footer>
          <button type="button" className="btn ghost" onClick={onClose}>Скасувати</button>
          <button className="btn" disabled={busy}>{busy ? 'Зберігаю…' : 'Зберегти'}</button>
        </footer>
      </form>
    </Modal>
  )
}

function DeleteBot({ item, onDone, onClose }) {
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const remove = async () => {
    setBusy(true)
    setError('')
    try {
      onDone(await api.bots.remove(item.id))
    } catch (err) {
      setError(err.message)
      setBusy(false)
    }
  }
  return (
    <Modal title="Видалити бота?" onClose={onClose}>
      <p>Бот <b>@{item.username}</b> перестане відповідати. Його клієнтам ({item.users}) далі писатиме основний бот —
        але лише тим, хто вже має з ним чат.</p>
      <p className="faint">Замовлення лишаються в історії. Тимчасово зупинити бота можна кнопкою «Вимкнути».</p>
      {error && <p className="error">{error}</p>}
      <footer>
        <button className="btn ghost" onClick={onClose}>Скасувати</button>
        <button className="btn danger" onClick={remove} disabled={busy}>{busy ? 'Видаляю…' : 'Видалити'}</button>
      </footer>
    </Modal>
  )
}

/** Кілька ботів одного магазину: різні назви, спільні каталог, замовлення й команда. */
export default function Bots() {
  const [state, setState] = useState(null)
  const [error, setError] = useState('')
  const [dialog, setDialog] = useState(null)
  const [busy, setBusy] = useState(0)

  const load = useCallback(() => {
    setError('')
    api.bots.list().then(setState).catch((err) => setError(err.message))
  }, [])
  useEffect(() => { load() }, [load])

  const done = (next) => {
    setState(next)
    setDialog(null)
  }

  const act = async (item, call) => {
    setBusy(item.id)
    setError('')
    try {
      setState(await call())
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(0)
    }
  }

  const primary = state?.primary
  const list = state?.bots || []
  const full = state && list.length >= state.limit

  return (
    <div className="bots-page">
      <PageHeader
        title="Боти"
        help="bots"
        description="Кілька Telegram-ботів з різними назвами для одного магазину. Каталог, кошик, замовлення, бонуси й менеджери — спільні."
        actions={<button className="btn" onClick={() => setDialog({ kind: 'add' })} disabled={!state || full}>Додати бота</button>}
      />
      {error && <p className="error">{error}</p>}
      {!state && !error && <p className="faint">Завантаження…</p>}

      {primary && (
        <SectionCard title="Основний бот" className="u-mb-4"
                     description="Задається BOT_TOKEN на сервері. Через нього йдуть сповіщення в адмінський чат.">
          <div className="bots-row">
            <div className="bots-main">
              <p className="u-m-0">
                <b>{primary.username ? `@${primary.username}` : 'Без юзернейму'}</b>{' '}
                <StateBadge tone={primary.configured ? 'ok' : 'bad'}>{primary.configured ? 'працює' : 'не задано'}</StateBadge>
              </p>
              <Links item={primary} />
            </div>
            <Stats item={primary} />
          </div>
        </SectionCard>
      )}

      {state && (
        <SectionCard title="Додаткові боти"
                     description={state.mode === 'webhook'
                       ? 'Вебхук нового бота реєструється одразу після додавання.'
                       : 'Процес бота підхоплює зміни сам, приблизно за 30 секунд. Усі боти працюють паралельно.'}>
          {list.length === 0 ? (
            <p className="faint u-m-0">
              Ще жодного. Створіть бота в @BotFather (/newbot), задайте йому імʼя та аватарку, скопіюйте токен
              і натисніть «Додати бота».
            </p>
          ) : (
            <ul className="bots-list">
              {list.map((item) => (
                <li key={item.id} className={item.enabled ? '' : 'off'}>
                  <div className="bots-row">
                    <div className="bots-main">
                      <p className="u-m-0">
                        <b>{item.title || `@${item.username}`}</b>{' '}
                        {!item.enabled
                          ? <StateBadge tone="neutral">вимкнено</StateBadge>
                          : item.lastError
                            ? <StateBadge tone="bad">помилка</StateBadge>
                            : <StateBadge tone="ok">працює</StateBadge>}
                      </p>
                      <Links item={item} />
                      {item.lastError && <p className="error u-m-0">{item.lastError}</p>}
                      {item.checkedAt && <p className="faint u-m-0">Перевірено {when(item.checkedAt)}</p>}
                    </div>
                    <Stats item={item} />
                  </div>
                  <div className="bots-actions">
                    <button className="btn ghost small" disabled={busy === item.id}
                            onClick={() => act(item, () => api.bots.update(item.id, { enabled: !item.enabled }))}>
                      {item.enabled ? 'Вимкнути' : 'Увімкнути'}
                    </button>
                    <button className="btn ghost small" disabled={busy === item.id}
                            onClick={() => act(item, () => api.bots.check(item.id))}>
                      Перевірити
                    </button>
                    <button className="btn ghost small" onClick={() => setDialog({ kind: 'edit', item })}>Змінити</button>
                    <button className="btn ghost small" onClick={() => setDialog({ kind: 'delete', item })}>Видалити</button>
                  </div>
                </li>
              ))}
            </ul>
          )}
        </SectionCard>
      )}

      {dialog?.kind === 'add' && <AddBot onDone={done} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'edit' && <EditBot item={dialog.item} onDone={done} onClose={() => setDialog(null)} />}
      {dialog?.kind === 'delete' && <DeleteBot item={dialog.item} onDone={done} onClose={() => setDialog(null)} />}
    </div>
  )
}
