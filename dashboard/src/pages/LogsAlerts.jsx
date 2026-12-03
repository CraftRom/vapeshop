import { useEffect, useState } from 'react'
import { api } from '../api'
import { StateBadge } from '../components/StateBadge'

// Підписи порогів. Для безпеки — власна шкала критичності: невдалий вхід
// пишеться як info, але знати про нього треба.
const LEVEL_TEXT = {
  warning: 'Попередження і вище',
  error: 'Помилки і вище',
  critical: 'Лише критичні',
  notice: 'Варте уваги і вище',
  alarm: 'Лише тривоги',
}

function when(value) {
  const d = new Date(value)
  return Number.isNaN(d.getTime()) ? '' : d.toLocaleString('uk-UA')
}

/** Сповіщення в Telegram: куди, що саме і як пройшли останні. */
export default function LogsAlerts({ onChanged }) {
  const [state, setState] = useState(null)
  const [rules, setRules] = useState({})
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const [saved, setSaved] = useState(false)
  const [testing, setTesting] = useState('')
  const [testResult, setTestResult] = useState(null)

  const apply = (next) => {
    setState(next)
    const map = {}
    for (const rule of next.rules || []) map[rule.section] = { enabled: rule.enabled, level: rule.level }
    setRules(map)
  }

  useEffect(() => {
    api.logs.alerts().then(apply).catch((err) => setError(err.message))
  }, [])

  const dirty = state && (state.rules || []).some((rule) => {
    const now = rules[rule.section]
    return now && (now.enabled !== rule.enabled || now.level !== rule.level)
  })

  const change = (section, patch) => {
    setSaved(false)
    setRules((prev) => ({ ...prev, [section]: { ...prev[section], ...patch } }))
  }

  const save = async () => {
    setSaving(true)
    setError('')
    try {
      apply(await api.logs.saveAlerts(rules))
      setSaved(true)
      onChanged?.()
    } catch (err) {
      setError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const test = async (section) => {
    setTesting(section)
    setTestResult(null)
    try {
      const result = await api.logs.testAlert(section)
      setTestResult({ section, ...result })
      // Перевірка теж лягає в історію — оновлюємо її.
      api.logs.alerts().then((next) => setState((prev) => ({ ...prev, recent: next.recent })))
        .catch(() => {})
    } catch (err) {
      setTestResult({ section, ok: false, description: err.message })
    } finally {
      setTesting('')
    }
  }

  if (!state) {
    return (
      <div className="card">
        {error ? <p className="error u-m-0">{error}</p> : <p className="faint u-m-0">Завантаження…</p>}
      </div>
    )
  }

  const target = state.target || {}
  const titleOf = Object.fromEntries((state.rules || []).map((r) => [r.section, r.title]))

  return (
    <div className="logs-alerts">
      <div className="card">
        <h2 className="u-mt-0">Куди йдуть сповіщення</h2>
        {target.configured ? (
          <p className="u-m-0">
            <StateBadge tone="ok">налаштовано</StateBadge>{' '}
            Чат <code>{target.chatId}</code>
            {target.topicId ? <>, гілка <code>{target.topicId}</code></> : ', без окремої гілки'}.
          </p>
        ) : (
          <p className="u-m-0">
            <StateBadge tone="bad">не налаштовано</StateBadge>{' '}
            {target.botConfigured
              ? 'Не вказано адмінський чат. '
              : 'Не задано токен бота. '}
            Сповіщення пишуться лише в журнал.
          </p>
        )}
        <p className="faint u-mb-0">
          Чат і гілку задають у «Налаштуваннях» (адмінський чат і гілка для помилок).
          Однакові помилки згортаються на 10 хвилин, не більше 10 повідомлень на хвилину.
        </p>
        {testResult && (
          <p className={testResult.ok ? 'u-mb-0' : 'error u-mb-0'}>
            {testResult.ok
              ? `Пробне сповіщення «${titleOf[testResult.section] || testResult.section}» доставлено.`
              : `Не доставлено: ${testResult.description || testResult.reason || 'невідома причина'}`}
          </p>
        )}
      </div>

      <div className="card">
        <h2 className="u-mt-0">Що надсилати</h2>
        {error && <p className="error">{error}</p>}
        <ul className="logs-rules">
          {(state.rules || []).map((rule) => {
            const current = rules[rule.section] || rule
            return (
              <li key={rule.section} className={current.enabled ? '' : 'off'}>
                <label className="logs-rule-toggle">
                  <input type="checkbox" checked={current.enabled}
                         onChange={(e) => change(rule.section, { enabled: e.target.checked })} />
                  <b>{rule.title}</b>
                </label>
                <select className="input" value={current.level} disabled={!current.enabled}
                        aria-label={`Поріг для розділу ${rule.title}`}
                        onChange={(e) => change(rule.section, { level: e.target.value })}>
                  {(rule.levels || []).map((level) => (
                    <option key={level} value={level}>{LEVEL_TEXT[level] || level}</option>
                  ))}
                </select>
                <button type="button" className="btn ghost small" disabled={Boolean(testing)}
                        onClick={() => test(rule.section)}>
                  {testing === rule.section ? 'Надсилаю…' : 'Перевірити'}
                </button>
              </li>
            )
          })}
        </ul>
        <div className="logs-actions u-mt-3">
          <button className="btn" onClick={save} disabled={!dirty || saving}>
            {saving ? 'Зберігаю…' : 'Зберегти правила'}
          </button>
          {saved && !dirty && <span className="faint">Збережено. Сервіси підхоплять за хвилину.</span>}
        </div>
      </div>

      <div className="card">
        <h2 className="u-mt-0">Останні сповіщення</h2>
        {(state.recent || []).length === 0 ? (
          <p className="faint u-m-0">Ще жодного — або журнал старший за ці записи.</p>
        ) : (
          <ul className="logs-recent">
            {state.recent.map((item, i) => (
              <li key={`${item.time}-${i}`}>
                <StateBadge tone={item.event === 'alerts.failed' ? 'bad'
                  : item.event === 'alerts.test' ? 'info' : 'ok'}>
                  {item.event === 'alerts.failed' ? 'не доставлено'
                    : item.event === 'alerts.test' ? 'перевірка'
                      : item.event === 'alerts.rules.updated' ? 'правила' : 'надіслано'}
                </StateBadge>
                <span className="faint">{when(item.time)}</span>
                <span>{titleOf[item.section] || item.section || '—'}</span>
                <span className="faint">{item.message}</span>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
