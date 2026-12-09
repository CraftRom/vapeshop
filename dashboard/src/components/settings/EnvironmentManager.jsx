import { useEffect, useMemo, useState } from 'react'

import { api } from '../../api'
import { ErrorBar, Loading, Modal, useToast } from '../ui'
import { StateBadge } from '../StateBadge'
import {
  ENV_FILTERS, ENV_SOURCES, envChangeText, envDraftSet, envMatches, envPayload,
} from '../../settingsModel'

/** Керування змінними оточення сервера.
 *
 * Безпека — на бекенді (лише системний адміністратор, пароль на кожну дію,
 * секрети не повертаються, ревізія файла, журнал без значень). Тут —
 * зрозумілість: що змінено, звідки значення, що станеться після
 * збереження й що ще чекає перезапуску.
 */
export default function EnvironmentManager() {
  const notify = useToast()
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [draft, setDraft] = useState({})
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('all')
  const [dialog, setDialog] = useState(null) // 'save' | 'apply' | 'rollback'
  const [restarting, setRestarting] = useState(false)

  const load = () => api.settings.env.get().then((next) => { setData(next); setError('') }).catch((err) => setError(err.message))
  useEffect(() => { load() }, [])

  const dirty = Object.keys(draft).length
  useEffect(() => {
    if (!dirty) return
    const warn = (event) => { event.preventDefault(); event.returnValue = '' }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [dirty])

  const items = data?.items || []
  const byField = useMemo(() => Object.fromEntries(items.map((item) => [item.field, item])), [items])
  const shown = items.filter((item) => envMatches(item, query, filter))
  const groups = (data?.groups || []).map((group) => ({ ...group, items: shown.filter((item) => item.group === group.id) }))
    .filter((group) => group.items.length)
  const change = (item, next) => setDraft((current) => envDraftSet(current, item.field, next, item))

  // Після перезапуску API коротко недоступний: чекаємо, поки він повернеться
  useEffect(() => {
    if (!restarting) return
    let stop = false
    const started = Date.now()
    const tick = async () => {
      if (stop) return
      await new Promise((resolve) => setTimeout(resolve, 3000))
      try {
        const next = await api.settings.env.get()
        if (Date.now() - started > 6000 && !next.pending.length) {
          setData(next); setRestarting(false); notify('Сервіси перезапущено, нові значення діють')
          return
        }
      } catch { /* API ще піднімається */ }
      if (Date.now() - started > 120000) { setRestarting(false); setError('Сервіси не відповіли за 2 хв. Перевірте docker compose ps на сервері'); return }
      tick()
    }
    tick()
    return () => { stop = true }
  }, [restarting])

  if (error && !data) return <ErrorBar error={error} />
  if (!data) return <Loading />

  const panelCount = items.filter((item) => item.source === 'panel').length
  return (
    <div className="env-manager">
      <ErrorBar error={error} />
      {data.disabled && (
        <div className="env-banner bad" role="alert">
          <strong>Зміни з панелі вимкнено на сервері.</strong>
          <span>У .env задано ENV_OVERRIDES_DISABLED=1 — діють лише значення з файла. Редагування недоступне.</span>
        </div>
      )}
      {restarting ? (
        <div className="env-banner info" role="status"><strong>Перезапуск…</strong><span>Сервіси бекенду перечитують змінні. Панель знову відповість за 10–30 секунд.</span></div>
      ) : data.pending.length > 0 && (
        <div className="env-banner warn" role="status">
          <div>
            <strong>Збережено, але ще не діє: {data.pending.length}</strong>
            <span>Запущені процеси прочитають нові значення після перезапуску: {data.pending.join(', ')}</span>
          </div>
          <button type="button" className="btn small" onClick={() => setDialog('apply')}>Застосувати зараз</button>
        </div>
      )}

      <div className="env-summary">
        <div><span className="env-summary-value">{items.length}</span><span>змінних</span></div>
        <div><span className="env-summary-value">{panelCount}</span><span>змінено в панелі</span></div>
        <div><span className="env-summary-value">{items.filter((i) => i.secret && i.set).length}</span><span>секретів задано</span></div>
        <div className="env-summary-actions">
          <button type="button" className="btn ghost small" disabled={!data.can_rollback || data.disabled} onClick={() => setDialog('rollback')}>↶ Відкотити останню зміну</button>
        </div>
      </div>

      <div className="env-toolbar">
        <input className="input" type="search" aria-label="Пошук змінних" placeholder="Знайти змінну: BOT_TOKEN, домен, журнал…" value={query} onChange={(event) => setQuery(event.target.value)} />
        <div className="env-filters" role="group" aria-label="Фільтр змінних">
          {ENV_FILTERS.map((item) => (
            <button key={item.id} type="button" className={`chip-button ${filter === item.id ? 'active' : ''}`} aria-pressed={filter === item.id} onClick={() => setFilter(item.id)}>{item.label}</button>
          ))}
        </div>
      </div>

      {!query && (filter === 'all' || filter === 'secret') && byField.bot_token && (
        <BotConnect item={byField.bot_token} username={byField.bot_username} draft={draft}
          disabled={data.disabled || restarting}
          onUsername={(name) => change(byField.bot_username, { value: name })} />
      )}

      {!groups.length && <div className="card"><p className="u-m-0">Нічого не знайдено.</p></div>}
      {groups.map((group) => (
        <section className="card env-group" key={group.id} aria-labelledby={`env-group-${group.id}`}>
          <header className="env-group-head">
            <h3 id={`env-group-${group.id}`}>{group.title}</h3>
            <p className="faint">{group.description}</p>
          </header>
          <div className="env-rows">
            {group.items.map((item) => (
              <EnvRow key={item.field} item={item} change={draft[item.field]} disabled={data.disabled || restarting} onChange={(next) => change(item, next)} />
            ))}
          </div>
        </section>
      ))}

      {data.history.length > 0 && (
        <section className="card env-history" aria-labelledby="env-history-title">
          <h3 id="env-history-title">Журнал змін</h3>
          <p className="faint">Лише назви змінних — значення в журнал не потрапляють.</p>
          <ol>
            {data.history.map((row, index) => (
              <li key={index}>
                <time>{new Date(row.at * 1000).toLocaleString('uk-UA')}</time>
                <span>{row.actor}</span>
                <strong>{{ changed: 'змінено', rolled_back: 'відкат', restart: 'перезапуск' }[row.action] || row.action}</strong>
                <code>{row.keys.map((key) => key.toUpperCase()).join(', ') || '—'}</code>
              </li>
            ))}
          </ol>
        </section>
      )}

      <div className={`settings-save-bar ${dirty ? 'dirty' : ''}`} role="region" aria-label="Збереження змінних оточення">
        <span role="status">{dirty ? `Змін у чернетці: ${dirty}` : 'Чернетка порожня'}</span>
        <div className="row">
          <button type="button" className="btn ghost small" disabled={!dirty} onClick={() => setDraft({})}>Скасувати</button>
          <button type="button" className="btn small" disabled={!dirty || data.disabled} onClick={() => setDialog('save')}>Перевірити й зберегти…</button>
        </div>
      </div>

      {dialog && (
        <ConfirmDialog
          kind={dialog}
          draft={draft}
          byField={byField}
          revision={data.revision}
          canApply={Boolean(data.supervised)}
          onClose={() => setDialog(null)}
          onDone={(result) => {
            setDialog(null)
            if (dialog === 'apply') {
              notify(result.message)
              if (result.restarting) setRestarting(true)
              return
            }
            const saved = result.saved || result
            setData(saved)
            setDraft({})
            if (saved.warning) setError(saved.warning)
            if (result.applied) {
              notify(result.applied.message || 'Змінні збережено, сервіси перезапускаються')
              if (result.applied.restarting) setRestarting(true)
              return
            }
            if (result.applyError) setError(`Змінні збережено, але не застосовано: ${result.applyError}. Натисніть «Застосувати зараз».`)
            notify(dialog === 'save' ? 'Змінні збережено. Застосуйте їх перезапуском' : 'Попередню версію повернено')
          }}
        />
      )}
    </div>
  )
}

/** Підключення бота: токен → перевірка в Telegram → імʼя бота → перезапуск.
 *
 * Перевіряє новий токен із чернетки (ще до збереження) або той, що діє.
 * Нічого не зберігає: збереження й перезапуск — звичайним шляхом нижче.
 */
function BotConnect({ item, username, draft, disabled, onUsername }) {
  const [busy, setBusy] = useState(false)
  const [result, setResult] = useState(null)
  const [error, setError] = useState('')
  const draftToken = draft.bot_token?.value || ''
  const draftName = draft.bot_username?.value
  const currentName = String(draftName ?? username?.value ?? '').replace(/^@/, '')

  const check = async () => {
    setBusy(true); setError(''); setResult(null)
    try {
      setResult(await api.settings.env.checkBot(draftToken))
    } catch (err) {
      setError(err.message)
    } finally {
      setBusy(false)
    }
  }

  const steps = item.set || draftToken
  return (
    <section className="card env-bot" aria-labelledby="env-bot-title">
      <header className="env-group-head">
        <h3 id="env-bot-title">🤖 Підключення бота</h3>
        <p className="faint">
          1. Створіть бота в @BotFather і скопіюйте токен. 2. Вставте його в <code>BOT_TOKEN</code> нижче («Замінити»)
          й натисніть «Перевірити». 3. Збережіть: з позначкою «Одразу застосувати» сервіси перезапустяться й бот запуститься сам.
        </p>
      </header>
      <div className="row">
        <StateBadge tone={draftToken ? 'info' : item.set ? 'success' : 'warning'}>
          {draftToken ? 'новий токен у чернетці' : item.set ? 'токен задано' : 'токен не задано'}
        </StateBadge>
        <button type="button" className="btn small" disabled={busy || disabled || !steps} onClick={check}>
          {busy ? 'Перевіряємо…' : draftToken ? 'Перевірити новий токен' : 'Перевірити бота'}
        </button>
      </div>
      <ErrorBar error={error} />
      {result && (
        <div className="env-bot-result" role="status">
          <p className="u-m-0">Telegram підтвердив: <strong>{result.name}</strong> <a href={result.link} target="_blank" rel="noreferrer">@{result.username}</a></p>
          {result.username && currentName.toLowerCase() !== result.username.toLowerCase() && (
            <button type="button" className="btn ghost small" disabled={disabled} onClick={() => onUsername(result.username)}>
              Підставити BOT_USERNAME = {result.username}
            </button>
          )}
        </div>
      )}
    </section>
  )
}

function EnvRow({ item, change, disabled, onChange }) {
  const [editing, setEditing] = useState(false)
  const [reveal, setReveal] = useState(false)
  const source = ENV_SOURCES[item.source] || ENV_SOURCES.default
  const changed = Boolean(change)
  const value = change && !change.generate && !change.reset ? change.value : item.value
  const inputId = `env-${item.field}`

  let control
  if (item.locked) {
    control = (
      <div className="env-locked">
        <span aria-hidden="true">🔒</span>
        <span>{item.secret ? (item.set ? 'Задано' : 'Не задано') : (String(item.value ?? '') || '—')}</span>
      </div>
    )
  } else if (item.secret) {
    control = (
      <div className="env-secret">
        <StateBadge tone={change?.generate || change?.value ? 'info' : item.set ? 'success' : 'warning'}>
          {change?.generate ? 'буде згенеровано' : change?.reset ? 'повернеться з .env' : change?.value ? 'нове значення' : item.set ? 'задано' : 'не задано'}
        </StateBadge>
        {(editing || change?.value) && !change?.generate && !change?.reset ? (
          <div className="env-secret-input">
            <input id={inputId} className="input" type={reveal ? 'text' : 'password'} autoComplete="new-password" spellCheck={false}
              aria-label={`Нове значення ${item.key}`} placeholder="Нове значення" value={change?.value || ''} disabled={disabled}
              onChange={(event) => onChange({ value: event.target.value })} />
            <button type="button" className="btn ghost small" onClick={() => setReveal((v) => !v)} aria-pressed={reveal}>{reveal ? 'Сховати' : 'Показати'}</button>
          </div>
        ) : (
          <button type="button" className="btn ghost small" disabled={disabled} onClick={() => setEditing(true)}>Замінити</button>
        )}
        {item.generate && !change?.generate && <button type="button" className="btn ghost small" disabled={disabled} onClick={() => onChange({ generate: true })}>Згенерувати на сервері</button>}
      </div>
    )
  } else if (item.type === 'bool') {
    const checked = String(value) === 'true'
    control = (
      <label className="env-switch">
        <input id={inputId} type="checkbox" role="switch" aria-label={item.key} checked={checked} disabled={disabled}
          onChange={(event) => onChange({ value: event.target.checked ? 'true' : 'false' })} />
        <span>{checked ? 'Увімкнено' : 'Вимкнено'}</span>
      </label>
    )
  } else if (item.options) {
    control = (
      <select id={inputId} className="input" aria-label={item.key} value={String(value ?? '')} disabled={disabled} onChange={(event) => onChange({ value: event.target.value })}>
        {!item.options.includes(String(value)) && <option value={String(value ?? '')}>{String(value ?? '') || '—'}</option>}
        {item.options.map((option) => <option key={option} value={option}>{option || '— вимкнено —'}</option>)}
      </select>
    )
  } else {
    const number = item.type === 'int' || item.type === 'float'
    control = (
      <input id={inputId} className="input" aria-label={item.key} spellCheck={false} disabled={disabled}
        type={number ? 'number' : 'text'} step={item.type === 'float' ? 'any' : undefined}
        min={item.range?.[0]} max={item.range?.[1]} value={String(value ?? '')}
        onChange={(event) => onChange({ value: event.target.value })} />
    )
  }

  return (
    <div className={`env-row ${changed ? 'changed' : ''} ${item.locked ? 'locked' : ''}`}>
      <div className="env-row-meta">
        <label htmlFor={item.locked ? undefined : inputId} className="env-row-label">{item.label}</label>
        <code className="env-key">{item.key}</code>
        <div className="env-row-badges">
          <StateBadge tone={source.tone}>{source.label}</StateBadge>
          {item.pending && <StateBadge tone="warning">чекає перезапуску</StateBadge>}
          {item.shadowed && <StateBadge tone="warning">діє значення з «Налаштувань»</StateBadge>}
          {changed && <StateBadge tone="info">у чернетці</StateBadge>}
        </div>
      </div>
      <div className="env-row-control">
        {control}
        {item.hint && !item.locked && <p className="faint env-hint">{item.hint}</p>}
        {item.locked && <p className="faint env-hint">{item.locked_reason}</p>}
        {item.shadowed && <p className="faint env-hint">Це поле збережене на сторінці налаштувань магазину, і там його значення має пріоритет. Змінюйте його там — ENV діє лише як значення за замовчуванням.</p>}
        {changed && item.danger && <p className="env-danger" role="note">⚠ {item.danger}</p>}
        <div className="env-row-actions">
          {changed && <button type="button" className="link-button" onClick={() => { setEditing(false); onChange(null) }}>Скасувати зміну</button>}
          {!changed && !item.locked && item.source === 'panel' && <button type="button" className="link-button" disabled={disabled} onClick={() => onChange({ reset: true })}>Повернути значення з .env</button>}
        </div>
      </div>
    </div>
  )
}

const DIALOGS = {
  save: { title: 'Зберегти змінні оточення', action: 'Зберегти', busy: 'Зберігаємо…' },
  apply: { title: 'Застосувати: перезапуск сервісів', action: 'Перезапустити', busy: 'Перезапуск…' },
  rollback: { title: 'Відкотити останню зміну', action: 'Відкотити', busy: 'Відкочуємо…' },
}

function ConfirmDialog({ kind, draft, byField, revision, canApply = false, onClose, onDone }) {
  const [password, setPassword] = useState('')
  const [agree, setAgree] = useState(false)
  // Збереження без перезапуску нічого не змінює для запущених процесів:
  // токен лежав у файлі, а Mini App і бот далі працювали без нього.
  const [applyNow, setApplyNow] = useState(canApply)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const text = DIALOGS[kind]
  const entries = Object.entries(draft).map(([field, change]) => ({ item: byField[field], change })).filter((row) => row.item)
  const dangers = kind === 'save' ? entries.filter(({ item }) => item.danger) : []
  const needsAgree = kind !== 'save' || dangers.length > 0

  const submit = async (event) => {
    event.preventDefault()
    if (busy || !password || (needsAgree && !agree)) return
    setBusy(true); setError('')
    try {
      let result
      if (kind === 'save') {
        result = await api.settings.env.update({ password, revision, ...envPayload(draft) })
        if (applyNow && canApply) {
          try {
            result = { saved: result, applied: await api.settings.env.apply({ password }) }
          } catch (err) {
            result = { saved: result, applyError: err.message }
          }
        }
      }
      else if (kind === 'rollback') result = await api.settings.env.rollback({ password, revision })
      else result = await api.settings.env.apply({ password })
      onDone(result)
    } catch (err) {
      setError(err.message)
      setPassword('')
    } finally {
      setBusy(false)
    }
  }

  return (
    <Modal title={text.title} className="env-confirm" onClose={() => !busy && onClose()} footer={<>
      <button type="button" className="btn ghost" disabled={busy} onClick={onClose}>Скасувати</button>
      <button type="submit" form="env-confirm-form" className={`btn ${kind === 'save' ? '' : 'danger'}`} disabled={busy || !password || (needsAgree && !agree)}>{busy ? text.busy : text.action}</button>
    </>}>
      <form id="env-confirm-form" onSubmit={submit} className="env-confirm-form">
        <ErrorBar error={error} />
        {kind === 'save' && (
          <ul className="env-change-list">
            {entries.map(({ item, change }) => (
              <li key={item.field}><code>{item.key}</code><span>{envChangeText(item, change)}</span></li>
            ))}
          </ul>
        )}
        {kind === 'apply' && <p>API, бот, планувальник і виконавець бекапів мʼяко завершать поточну роботу й піднімуться з новими значеннями. Панель буде недоступна 10–30 секунд, бот на цей час не відповідає.</p>}
        {kind === 'rollback' && <p>Повернеться версія змінних, що діяла перед останнім збереженням. Поточна версія лишиться в історії. Після відкату потрібен перезапуск.</p>}
        {dangers.length > 0 && (
          <div className="env-danger-box" role="alert">
            <strong>Наслідки цієї зміни</strong>
            <ul>{dangers.map(({ item }) => <li key={item.field}><code>{item.key}</code> — {item.danger}</li>)}</ul>
          </div>
        )}
        {kind === 'save' && canApply && (
          <label className="env-agree"><input type="checkbox" checked={applyNow} onChange={(event) => setApplyNow(event.target.checked)} /> Одразу застосувати: сервіси перезапустяться (10–30 секунд)</label>
        )}
        {needsAgree && (
          <label className="env-agree"><input type="checkbox" checked={agree} onChange={(event) => setAgree(event.target.checked)} /> Розумію наслідки й хочу продовжити</label>
        )}
        <label className="env-password">
          <span>Ваш пароль для підтвердження</span>
          <input className="input" type="password" autoComplete="current-password" autoFocus required value={password} onChange={(event) => setPassword(event.target.value)} aria-label="Пароль для підтвердження" />
        </label>
        <p className="faint u-m-0">Кожна дія зі змінними оточення підтверджується паролем і записується в журнал безпеки (лише назви змінних). Після кількох помилок поспіль підтвердження тимчасово блокується.</p>
      </form>
    </Modal>
  )
}
