import { memo, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { useLocation, useNavigate, useParams } from 'react-router-dom'

import { waitingLabel } from '../waiting'
import { api } from '../api'
import { ChatAttachment } from '../components/ChatAttachment'
import { Empty, ErrorBar, Loading, dateTime, useToast } from '../components/ui'
import { useVisiblePolling } from '../components/useVisiblePolling'
import { useChatMessages } from '../components/useChatMessages'
import { useChatViewport } from '../components/useChatViewport'
import { useChatDraft } from '../components/useChatDraft'
import { useSupportRead } from '../components/useSupportRead'
import { ChatDraftStatus, ChatLatest, ChatStatus } from '../components/ChatStatus'
import { NotificationCenter } from '../components/NotificationCenter'
import { RealtimeOrders } from '../components/RealtimeOrders'
import { useSupportLayoutSize, DEFAULT_INBOX_WIDTH, DEFAULT_CHAT_HEIGHT } from '../components/useSupportLayoutSize'
import { PageHeader } from '../components/page'
import { EVENTS } from '../storageKeys'

/** Touch screen without a hardware keyboard: Enter must not send. */
const touchKeyboard = () => typeof window !== 'undefined' && window.matchMedia?.('(pointer: coarse)').matches === true

const FILE_LABEL = {
  photo: 'Фото', document: 'Документ', video: 'Відео', voice: 'Голосове',
}

const EMPTY_STATS = { awaiting: 0, open: 0, closed: 0, total: 0, clients: 0, unread: 0 }


function clientName(thread) {
  const user = thread?.user || {}
  return user.first_name || (user.username ? `@${user.username}` : '') || `Telegram ${user.tg_id || ''}`
}

function clientMeta(thread) {
  const user = thread?.user || {}
  return [user.username ? `@${user.username}` : null, user.phone, user.tg_id ? `ID ${user.tg_id}` : null]
    .filter(Boolean).join(' · ')
}

function stamp(value) {
  if (!value) return 0
  const n = new Date(value).getTime()
  return Number.isFinite(n) ? n : 0
}

function closeDescription(thread, compact = false) {
  if (!thread || thread.status !== 'closed') return ''
  const when = thread.closed_at ? dateTime(thread.closed_at) : ''
  let who = 'Системою'
  if (thread.closed_by === 'client') who = 'Клієнтом'
  if (thread.closed_by === 'staff') who = thread.closed_by_name ? `Менеджером: ${thread.closed_by_name}` : 'Менеджером'

  let reason = ''
  if (thread.close_reason === 'done') reason = 'завершено клієнтом'
  if (thread.close_reason === 'manager') reason = 'завершено менеджером'
  if (thread.close_reason === 'order_switch') reason = 'клієнт перейшов до чату замовлення'
  if (thread.close_reason === 'deduplicate') reason = 'закрито під час виправлення дубльованих сесій'
  if (thread.close_reason === 'legacy') reason = 'історичне завершене звернення'

  if (compact) return [who, when].filter(Boolean).join(' · ')
  return [who, reason, when].filter(Boolean).join(' · ')
}

function Attachment({ threadId, message }) {
  return <ChatAttachment fileUrl={api.support.fileUrl(threadId, message.id)} message={message} />
}

function SessionRow({ thread, active, onClick }) {
  const wait = thread.status === 'open' ? waitingLabel(thread.waiting_since) : null
  return (
    <button
      type="button"
      className={`support-session ${active ? 'active' : ''}`}
      onClick={onClick}
    >
      <span className="support-session-main">
        <strong>Звернення #{thread.id}</strong>
        <span className={`support-state ${thread.status === 'closed' ? 'closed' : 'open'}`}>
          {thread.status === 'closed' ? 'Закрито' : 'В роботі'}
        </span>
      </span>
      <span className="support-session-side">
        <span className="faint">{thread.last_message_at ? dateTime(thread.last_message_at) : dateTime(thread.created_at)}</span>
        {thread.status === 'closed' && <span className="faint support-session-close">{closeDescription(thread, true)}</span>}
        {wait && <span className={`support-wait ${wait.level}`} title="Скільки клієнт чекає відповіді">{wait.text}</span>}
        {thread.unread_count > 0 && <span className="badge">{thread.unread_count}</span>}
      </span>
    </button>
  )
}

function ClientGroup({ group, selectedId, onSelect }) {
  return (
    <section className="support-client-group">
      <div className="support-client-head">
        <div className="support-client-identity">
          <strong>{clientName(group.threads[0])}</strong>
          <span className="faint support-thread-meta">{clientMeta(group.threads[0]) || 'Без контактів'}</span>
        </div>
        <div className="support-client-counters" aria-label="Статистика клієнта">
          <span title="Усього звернень">{group.threads.length} чат.</span>
          {group.openCount > 0 && <span className="support-mini-open">{group.openCount} відкрито</span>}
          {group.unread > 0 && <span className="badge">{group.unread}</span>}
        </div>
      </div>
      <div className="support-session-list">
        {group.threads.map((thread) => (
          <SessionRow
            key={thread.id}
            thread={thread}
            active={thread.id === selectedId}
            onClick={() => onSelect(thread.id)}
          />
        ))}
      </div>
    </section>
  )
}

const Conversation = memo(function Conversation({ threadId, onBack, onStatus, onDelete, standalone = false }) {
  const notify = useToast()
  useEffect(() => {
    document.body.classList.add('dashboard-chat-open')
    return () => document.body.classList.remove('dashboard-chat-open')
  }, [])
  const [thread, setThread] = useState(null)
  const [threadError, setThreadError] = useState('')
  const [text, setText, draft] = useChatDraft('support', threadId)
  const [busy, setBusy] = useState(false)
  const [uploadingPdf, setUploadingPdf] = useState(false)
  const actionRef = useRef(false)
  const lifecycle = useRef(0)
  const metadataRequest = useRef(null)
  const { messages, loading, error, refresh, appendSentMessage, hasOlder, loadingOlder, olderError, loadOlderMessages } = useChatMessages('support', threadId)
  const viewport = useChatViewport(messages, !loading && Boolean(thread))
  const read = useSupportRead(threadId, messages, viewport, !loading && Boolean(thread))

  const refreshThread = useCallback(async () => {
    const owner = lifecycle.current
    if (metadataRequest.current === owner) return
    metadataRequest.current = owner
    try {
      const fresh = await api.support.get(threadId)
      if (owner !== lifecycle.current) return
      setThread(current => JSON.stringify(current) === JSON.stringify(fresh) ? current : fresh)
      setThreadError('')
    } catch (err) {
      if (owner === lifecycle.current) setThreadError(err.message)
    } finally {
      if (metadataRequest.current === owner) metadataRequest.current = null
    }
  }, [threadId])
  useEffect(() => {
    lifecycle.current += 1
    refreshThread()
    return () => { lifecycle.current += 1 }
  }, [refreshThread])
  useVisiblePolling(refreshThread, 5000)
  useEffect(() => {
    let timer = null
    const changed = (event) => {
      if (Number(event.detail?.threadId) !== Number(threadId)) return
      clearTimeout(timer)
      timer = setTimeout(() => refreshThread().catch(() => {}), 120)
    }
    window.addEventListener('elfar:support:changed', changed)
    return () => { clearTimeout(timer); window.removeEventListener('elfar:support:changed', changed) }
  }, [threadId, refreshThread])
  const retry = () => { refresh(); refreshThread() }

  const send = async () => {
    const submitted = draft.snapshot()
    const body = submitted.text.trim()
    if (!body || !thread || thread.status !== 'open' || actionRef.current) return
    const owner = lifecycle.current
    actionRef.current = true
    setBusy(true)
    try {
      const result = await api.support.send(thread.id, body)
      draft.confirmSent(submitted)
      if (owner !== lifecycle.current) return
      if (!result.delivered) notify(result.warning || 'Telegram не підтвердив доставку', 'bad')
      viewport.jumpToLatest()
      appendSentMessage(result.message)
      refresh()
    } catch (err) {
      if (owner === lifecycle.current) notify(err.message, 'bad')
    } finally {
      actionRef.current = false
      if (owner === lifecycle.current) setBusy(false)
    }
  }

  const attachPdf = async (event) => {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file || !thread || thread.status !== 'open' || actionRef.current) return
    const owner = lifecycle.current
    actionRef.current = true
    setUploadingPdf(true)
    try {
      const result = await api.support.sendPdf(thread.id, file)
      if (owner !== lifecycle.current) return
      viewport.jumpToLatest()
      appendSentMessage(result.message)
      refresh()
    } catch (err) {
      if (owner === lifecycle.current) notify(err.message, 'bad')
    } finally {
      actionRef.current = false
      if (owner === lifecycle.current) setUploadingPdf(false)
    }
  }

  const closeSession = async () => {
    if (!thread || thread.status !== 'open' || actionRef.current) return
    const yes = window.confirm(
      `Закрити звернення #${thread.id}?\n\nКлієнт і менеджер більше не зможуть писати в цьому зверненні. Історія залишиться незмінною. Для наступного питання клієнт створить нове звернення через /ask.`
    )
    if (!yes) return
    const owner = lifecycle.current
    actionRef.current = true
    setBusy(true)
    try {
      const updated = await api.support.setStatus(thread.id, 'closed')
      if (owner !== lifecycle.current) return
      if (updated?.closed_by === 'staff') {
        notify('Звернення закрито; історія збережена.')
      } else {
        notify(`Звернення вже було закрито. ${closeDescription(updated) || ''}`.trim())
      }
      setThread(updated)
      await onStatus(thread.id, 'closed')
    } catch (err) {
      if (owner === lifecycle.current) notify(err.message, 'bad')
    } finally {
      actionRef.current = false
      if (owner === lifecycle.current) setBusy(false)
    }
  }

  const remove = async () => {
    if (!thread || thread.status !== 'closed' || actionRef.current) return
    const yes = window.confirm(
      `Стерти звернення #${thread.id} назавжди?\n\nБуде стерто всю історію цього конкретного чату. Інші звернення клієнта залишаться.`
    )
    if (!yes) return
    const owner = lifecycle.current
    actionRef.current = true
    setBusy(true)
    try {
      await api.support.remove(thread.id)
      if (owner !== lifecycle.current) return
      notify(`Звернення #${thread.id} видалено`)
      await onDelete(thread.id)
    } catch (err) {
      if (owner === lifecycle.current) notify(err.message, 'bad')
    } finally {
      actionRef.current = false
      if (owner === lifecycle.current) setBusy(false)
    }
  }

  if (!thread) {
    return <section className="support-conversation support-conversation-empty">
      <button className="btn ghost small support-mobile-back" onClick={onBack}>← Назад</button>
      <ChatStatus loading={!threadError} error={threadError} onRetry={retry} />
    </section>
  }

  const user = thread.user || {}
  const openPopout = () => {
    // A stable target for a thread re-focuses its existing window. Different
    // thread IDs never navigate or replace one another.
    const url = `${window.location.origin}/support/chat/${thread.id}`
    const popup = window.open(url, `elfar-support-${thread.id}`,
      'popup=yes,width=960,height=760,resizable=yes,scrollbars=yes')
    if (!popup) { notify('Браузер заблокував нове вікно. Дозвольте спливні вікна для цієї панелі.', 'bad'); return }
    try { popup.opener = null; popup.focus() } catch { /* browser controls window placement */ }
  }
  return (
    <section className="support-conversation">
      <header className="support-chat-head">
        <button className="btn ghost small support-mobile-back" onClick={onBack}>← Назад</button>
        <div className="support-chat-person">
          <div className="support-chat-title-row">
            <h2>{clientName(thread)}</h2>
            <span className={`support-state ${thread.status === 'closed' ? 'closed' : 'open'}`}>
              {thread.status === 'closed' ? 'Закрито' : 'В роботі'}
            </span>
            <span className="support-thread-number">#{thread.id}</span>
          </div>
          <div className="faint support-chat-meta">
            {user.username && <span>@{user.username}</span>}
            {user.phone && <a href={`tel:${user.phone}`}>{user.phone}</a>}
            {user.tg_id && <span>Telegram ID {user.tg_id}</span>}
            {thread.created_at && <span>від {dateTime(thread.created_at)}</span>}
            {user.bot_reachable === false && <span className="support-unreachable">бот недоступний</span>}
          </div>
          {thread.status === 'closed' && (
            <div className="support-closed-meta">{closeDescription(thread)}</div>
          )}
        </div>
        <div className="support-chat-actions">
          {!standalone && <button type="button" className="btn ghost small support-popout-button"
            onClick={openPopout} title="Відкрити лише цей чат в окремому вікні браузера">
            <span aria-hidden="true">▣</span> Окреме вікно
          </button>}
          {standalone && <button type="button" className="btn ghost small" onClick={onBack}>Закрити вікно</button>}
          {thread.status === 'open' ? (
            <button className="btn ghost small" onClick={closeSession} disabled={busy}>Закрити звернення</button>
          ) : (
            <button className="btn danger small" onClick={remove} disabled={busy}>Стерти звернення</button>
          )}
        </div>
      </header>

      <div className="support-sync-state">
      <ChatStatus loading={loading} error={error || threadError} onRetry={retry} />
      {read.error && <div className="chat-sync-status" role="status">
        <span>Не вдалося позначити видимі повідомлення прочитаними.</span>
        <button className="btn ghost small" onClick={read.retry}>Повторити позначення</button>
      </div>}
      </div>
      <div className="support-chat-log" ref={viewport.logRef} onScroll={viewport.onScroll}
        role="region" aria-label="Переписка підтримки" tabIndex={0}>
        <div className="chat-log-content">
        {olderError && <div className="chat-history-more" role="alert">
          <span>Попередні повідомлення не завантажилися.</span>
          <button className="btn ghost compact" onClick={loadOlderMessages} disabled={loadingOlder}>Завантажити попередні</button>
        </div>}
        {hasOlder && messages.length > 0 && <div className="chat-history-more">
          <button className="btn ghost compact" disabled={loadingOlder} onClick={loadOlderMessages}>
            {loadingOlder ? 'Завантажуємо…' : 'Показати попередні повідомлення'}
          </button>
        </div>}
        {!loading && messages.length === 0 ? (
          <div className="support-no-messages faint">Повідомлень ще немає.</div>
        ) : messages.map((message) => {
          return (
            <div
              key={message.id}
              data-message-id={message.id}
              data-direction={message.direction}
              className={`support-bubble ${message.direction === 'out' ? 'mine' : ''}`}
            >
              <div className="bubble-head faint support-message-head">
                <span className="support-message-author">
                  {message.direction === 'out' ? message.author || 'Менеджер' : message.author || 'Клієнт'}
                </span>
                <span className="support-message-time">
                  {message.created_at ? dateTime(message.created_at) : ''}
                </span>
              </div>
              {message.text && <div className="bubble-text">{message.text}</div>}
              {message.file_kind && <Attachment threadId={thread.id} message={message} />}
            </div>
          )
        })}
        </div>
      </div>

      <ChatLatest viewport={viewport} />
      <div className="support-compose">
        {thread.status === 'closed' ? (
          <div className="support-compose-note support-compose-closed">
            <strong>Це звернення завершено.</strong> Відповідати в ньому або відкривати його знову не можна.
            Для нового питання клієнт створює окреме звернення через «🆘 Підтримка» або /ask.
          </div>
        ) : (
          <>
            <div className="support-compose-row">
              <textarea
                className="input"
                aria-label="Відповідь клієнту"
                rows={2}
                value={text}
                onChange={(e) => setText(e.target.value)}
                placeholder="Напишіть відповідь клієнту…"
                onKeyDown={(e) => {
                  // A phone keyboard has no Shift: there Enter starts a new line
                  // and the button sends (UI-011).
                  if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && !touchKeyboard()) {
                    e.preventDefault()
                    send()
                  }
                }}
              />
              <label className={`btn ghost small chat-pdf-upload${uploadingPdf ? ' is-uploading' : ''}`} title="Надіслати PDF клієнту (до 15 МБ)">
                {uploadingPdf ? 'Завантаження…' : '📎 PDF'}
                <input type="file" accept="application/pdf,.pdf" onChange={attachPdf} disabled={busy || uploadingPdf} />
              </label>
              <button className="btn" onClick={send} disabled={busy || uploadingPdf || !text.trim()}>
                {busy ? 'Надсилаємо…' : 'Надіслати'}
              </button>
            </div>
            <ChatDraftStatus text={text} status={draft.status} />
            <div className="faint support-compose-hint">{touchKeyboard() ? 'Enter — новий рядок · «Надіслати» — відправити' : 'Enter — надіслати · Shift+Enter — новий рядок'}</div>
          </>
        )}
      </div>
    </section>
  )
})

export function SupportChatWindow() {
  const { id } = useParams()
  const navigate = useNavigate()
  const threadId = Number(id)
  const valid = Number.isSafeInteger(threadId) && threadId > 0 && threadId <= 2147483647
  useEffect(() => {
    if (window.opener) { try { window.opener = null } catch { /* browser policy */ } }
    const previousTitle = document.title
    document.title = valid ? `Звернення #${threadId} · ELFar Shop` : 'Чат · ELFar Shop'
    return () => { document.title = previousTitle }
  }, [threadId, valid])
  const leave = () => {
    window.close()
    // Tabs opened manually cannot close themselves; keep a useful fallback.
    if (!window.closed) navigate(valid ? `/support?thread=${threadId}` : '/support')
  }
  if (!valid) return <div className="support-popout-page"><div className="card">Некоректний номер звернення.</div></div>
  return <div className="support-popout-page">
    <RealtimeOrders />
    <NotificationCenter headless />
    <Conversation key={threadId} threadId={threadId} standalone onBack={leave}
      onStatus={async () => {}} onDelete={leave} />
    <div className="support-popout-audio-hint" aria-live="polite">
      Звуки чатів — за налаштуваннями сповіщень панелі. Для запуску звуку браузер може вимагати першого натискання.
    </div>
  </div>
}
const threadFromSearch = (search) => {
  const value = Number(new URLSearchParams(search).get('thread') || 0)
  return Number.isInteger(value) && value > 0 ? value : null
}
const isPhone = () => window.matchMedia('(max-width: 760px)').matches

export default function Support() {
  const navigate = useNavigate()
  const location = useLocation()
  const initialThreadId = useMemo(() => {
    const value = Number(new URLSearchParams(window.location.search).get('thread') || 0)
    return Number.isInteger(value) && value > 0 ? value : null
  }, [])
  // Перехід із системного сповіщення має відкрити конкретну сесію навіть
  // якщо менеджер уже встиг її закрити, тому deep-link починає з «Усі».
  const [status, setStatus] = useState(initialThreadId ? 'all' : 'open')
  const [query, setQuery] = useState('')
  // ?sort=waiting — перехід з огляду «Потребує дії»: одразу ті, хто довше чекає.
  const [sort, setSort] = useState(() => (
    new URLSearchParams(window.location.search).get('sort') === 'waiting' ? 'waiting' : 'recent'))
  const [threads, setThreads] = useState([])
  const [stats, setStats] = useState(EMPTY_STATS)
  const [selectedId, setSelectedId] = useState(initialThreadId)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const filterRef = useRef(status)
  filterRef.current = status
  const selectedRef = useRef(selectedId)
  selectedRef.current = selectedId
  const listSequence = useRef(0)
  const chatSize = useSupportLayoutSize()

  const loadThreads = useCallback(async (quiet = false) => {
    const sequence = ++listSequence.current
    if (!quiet) setLoading(true)
    try {
      const [data, nextStats] = await Promise.all([
        api.support.list(status),
        api.support.stats(),
      ])
      if (sequence !== listSequence.current) return
      setThreads(current => JSON.stringify(current) === JSON.stringify(data) ? current : data)
      setStats(current => JSON.stringify(current) === JSON.stringify(nextStats || EMPTY_STATS) ? current : nextStats || EMPTY_STATS)
      setError('')

      if (!selectedRef.current && data.length && !window.matchMedia('(max-width: 760px)').matches) {
        setSelectedId(data[0].id)
      }
    } catch (err) {
      if (sequence === listSequence.current) setError(err.message)
    } finally {
      if (sequence === listSequence.current) setLoading(false)
    }
  }, [status])

  useEffect(() => {
    loadThreads()
    return () => { listSequence.current += 1 }
  }, [loadThreads])
  const pollInbox = useCallback(() => loadThreads(true), [loadThreads])
  useVisiblePolling(pollInbox, 15000)
  useEffect(() => {
    let timer = null
    const changed = () => {
      clearTimeout(timer)
      timer = setTimeout(() => pollInbox().catch(() => {}), 110)
    }
    window.addEventListener('elfar:support:changed', changed)
    return () => { clearTimeout(timer); window.removeEventListener('elfar:support:changed', changed) }
  }, [pollInbox])
  useEffect(() => {
    let timer = null
    const onRead = () => { clearTimeout(timer);timer = setTimeout(pollInbox, 200) }
    window.addEventListener(EVENTS.supportRead, onRead)
    return () => { clearTimeout(timer);window.removeEventListener(EVENTS.supportRead, onRead) }
  }, [pollInbox])

  const groups = useMemo(() => {
    const needle = query.trim().toLowerCase()
    const map = new Map()

    for (const item of threads) {
      const user = item.user || {}
      const haystack = [user.first_name, user.username, user.phone, user.tg_id, item.id]
        .filter(Boolean).join(' ').toLowerCase()
      if (needle && !haystack.includes(needle)) continue

      const key = String(item.user_id)
      if (!map.has(key)) {
        map.set(key, { key, threads: [], unread: 0, openCount: 0, lastAt: 0, firstAt: Infinity, waitingAt: Infinity })
      }
      const group = map.get(key)
      group.threads.push(item)
      group.unread += Number(item.unread_count || 0)
      if (item.status === 'open') group.openCount += 1
      if (item.status === 'open' && item.waiting_since) group.waitingAt = Math.min(group.waitingAt, stamp(item.waiting_since) || Infinity)
      const last = stamp(item.last_message_at || item.updated_at || item.created_at)
      const first = stamp(item.created_at)
      group.lastAt = Math.max(group.lastAt, last)
      group.firstAt = Math.min(group.firstAt, first || Infinity)
    }

    const items = [...map.values()]
    for (const group of items) {
      group.threads.sort((a, b) => stamp(b.last_message_at || b.updated_at) - stamp(a.last_message_at || a.updated_at))
    }

    items.sort((a, b) => {
      // Хто довше чекає відповіді — вгорі; ті, кому вже відповіли, — нижче за звичайним порядком.
      if (sort === 'waiting') return (a.waitingAt - b.waitingAt) || (b.lastAt - a.lastAt)
      if (sort === 'unread') return (b.unread - a.unread) || (b.lastAt - a.lastAt)
      if (sort === 'name') return clientName(a.threads[0]).localeCompare(clientName(b.threads[0]), 'uk')
      if (sort === 'oldest') return (a.firstAt - b.firstAt) || (a.lastAt - b.lastAt)
      return b.lastAt - a.lastAt
    })
    return items
  }, [threads, query, sort])

  // UI-011: the open conversation lives in the address. On a phone opening it
  // from the list adds a history entry, so the system Back gesture returns to
  // the list instead of leaving the page.
  const select = (id) => {
    setSelectedId(id)
    setError('')
    if (threadFromSearch(location.search) === id) return
    const fromList = isPhone() && !selectedRef.current
    navigate({ search: `?thread=${id}` }, { replace: !fromList, state: fromList ? { supportList: true } : null })
  }
  const fromList = Boolean(location.state?.supportList)
  const back = useCallback(() => {
    if (fromList) { navigate(-1); return }
    setSelectedId(null)
    navigate({ search: '' }, { replace: true })
  }, [fromList, navigate])
  useEffect(() => {
    const id = threadFromSearch(location.search)
    if (id) setSelectedId(id)
    else if (isPhone()) setSelectedId(null)
  }, [location.search])
  useEffect(() => {
    // Selection cleared by a filter change or deletion: drop the stale address.
    if (selectedId === null && threadFromSearch(window.location.search)) navigate({ search: '' }, { replace: true })
  }, [selectedId, navigate])

  const changeFilter = (next) => {
    setStatus(next)
    setSelectedId(null)
  }

  const statusChanged = async (id, next) => {
    await loadThreads(true)
    if (filterRef.current !== 'all' && next !== filterRef.current) setSelectedId(current => current === id ? null : current)
  }

  const deleted = async (id) => {
    setSelectedId(current => current === id ? null : current)
    await loadThreads(true)
  }

  return (
    <>
      <PageHeader
        help="support"
        className="support-page-head"
        title="Підтримка"
        description="Окремі звернення з /ask зберігаються в історії та групуються по клієнтах"
        actions={<>
          <button className="btn ghost support-refresh" onClick={() => loadThreads()} disabled={loading}>
            Оновити
          </button>
        </>}
      />

      <div className="support-stats" aria-label="Статистика підтримки">
        <button className={`support-stat ${status === 'open' ? 'active' : ''}`} onClick={() => changeFilter('open')}>
          <span>В роботі</span><strong>{stats.open}</strong>
        </button>
        <button className={`support-stat ${status === 'closed' ? 'active' : ''}`} onClick={() => changeFilter('closed')}>
          <span>Закриті</span><strong>{stats.closed}</strong>
        </button>
        <button className={`support-stat ${status === 'all' ? 'active' : ''}`} onClick={() => changeFilter('all')}>
          <span>Усього чатів</span><strong>{stats.total}</strong>
        </button>
        <div className="support-stat passive">
          <span>Клієнтів</span><strong>{stats.clients}</strong>
        </div>
        <button className={`support-stat ${stats.awaiting ? 'has-unread' : ''} ${status === 'open' && sort === 'waiting' ? 'active' : ''}`}
          title="Відкриті звернення, де останнім писав клієнт" onClick={() => { changeFilter('open'); setSort('waiting') }}>
          <span>Чекають відповіді</span><strong>{stats.awaiting ?? 0}</strong>
        </button>
        <div className={`support-stat passive ${stats.unread ? 'has-unread' : ''}`}>
          <span>Непрочитані</span><strong>{stats.unread}</strong>
        </div>
      </div>

      <div className={`support-layout ${selectedId ? 'has-selection' : ''}`}
        ref={chatSize.containerRef}
        style={{ '--support-inbox-width': `${chatSize.width}px`, '--support-chat-height': `${chatSize.appliedHeight}px` }}>
        <aside className="support-inbox card">
          <div className="support-filters">
            <div className="support-tabs" role="group" aria-label="Статус звернень">
              {[
                ['open', 'В роботі', stats.open],
                ['closed', 'Закриті', stats.closed],
                ['all', 'Усі', stats.total],
              ].map(([key, label, count]) => (
                <button
                  key={key}
                  type="button"
                  className={`btn small ${status === key ? '' : 'ghost'}`}
                  aria-pressed={status === key}
                  onClick={() => changeFilter(key)}
                >
                  {label}{count != null && <span className="support-tab-count">{count}</span>}
                </button>
              ))}
            </div>
            <input
              className="input"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Ім’я, @username, телефон, ID або № чату"
            />
            <select className="input support-sort" aria-label="Порядок звернень" value={sort} onChange={(e) => setSort(e.target.value)}>
              <option value="recent">Спочатку активні</option>
              <option value="waiting">Довше чекають відповіді</option>
              <option value="unread">Спочатку непрочитані</option>
              <option value="name">За ім’ям клієнта</option>
              <option value="oldest">Спочатку найстаріші</option>
            </select>
          </div>

          <ErrorBar error={error} />
          <div className="support-thread-list">
            {loading ? <Loading rows={5} /> : groups.length === 0 ? (
              <Empty title="Звернень немає">
                Нові чати створюються після /ask. Закриті залишаються в історії, доки їх не видалять вручну.
              </Empty>
            ) : groups.map((group) => (
              <ClientGroup
                key={group.key}
                group={group}
                selectedId={selectedId}
                onSelect={select}
              />
            ))}
          </div>
        </aside>

        <div className="support-width-divider" role="separator" aria-label="Змінити ширину списку чатів"
          aria-orientation="vertical" tabIndex={0}
          aria-valuemin={240} aria-valuemax={chatSize.maxWidth} aria-valuenow={Math.min(chatSize.width, chatSize.maxWidth)}
          title="Перетягніть для зміни ширини. Подвійне натискання — відновити."
          onPointerDown={(event) => chatSize.beginResize(event, 'width')}
          onPointerMove={chatSize.moveResize} onPointerUp={chatSize.endResize}
          onPointerCancel={chatSize.endResize} onDoubleClick={() => chatSize.setWidth(DEFAULT_INBOX_WIDTH)}
          onKeyDown={(event) => chatSize.onKeyDown(event, 'width')} />

        {selectedId ? <Conversation
          key={selectedId}
          threadId={selectedId}
          onBack={back}
          onStatus={statusChanged}
          onDelete={deleted}
        /> : <div className="support-conversation-empty"><Empty title="Оберіть звернення">
          Відкрийте потрібний чат, щоб побачити його окрему історію.
        </Empty></div>}
        <div className="support-height-divider" role="separator" aria-label="Змінити висоту чатів"
          aria-orientation="horizontal" tabIndex={0}
          aria-valuemin={440} aria-valuemax={1100} aria-valuenow={chatSize.height}
          title="Перетягніть для зміни висоти. Подвійне натискання — відновити."
          onPointerDown={(event) => chatSize.beginResize(event, 'height')}
          onPointerMove={chatSize.moveResize} onPointerUp={chatSize.endResize}
          onPointerCancel={chatSize.endResize} onDoubleClick={() => chatSize.setHeight(DEFAULT_CHAT_HEIGHT)}
          onKeyDown={(event) => chatSize.onKeyDown(event, 'height')} />
      </div>
    </>
  )
}
