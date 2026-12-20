import { useEffect, useId, useRef, useState } from 'react'
import { createPortal } from 'react-dom'
import { Empty, ErrorBar, Loading, Modal } from './ui'
import { api, isAdmin } from '../api'
import { compressImage } from './imageCompress'
import './imageField.css'

const MAX_BYTES = 8 * 1024 * 1024
export const FOLDER_LABELS = {
  products: 'Товари', categories: 'Категорії', blog: 'Блог', broadcasts: 'Розсилки',
  promo: 'Промо-сторінки', site: 'Сайт і налаштування', other: 'Інше', unsorted: 'Нерозсортовані',
}
// Оригінал до стискання: фото з камери телефона буває 10–25 МБ.
const MAX_SOURCE_BYTES = 40 * 1024 * 1024
const TYPES = ['image/jpeg', 'image/png', 'image/gif', 'image/webp']
const humanSize = (bytes) =>
  bytes < 1024 * 1024
    ? `${Math.ceil(bytes / 1024)} КБ`
    : `${(bytes / 1024 / 1024).toFixed(1)} МБ`

export default function ImageField({
  value,
  onChange,
  label = 'Зображення',
  hint,
  onBusyChange,
  disabled = false,
  // Папка сховища («пак»): products, categories, blog, broadcasts, promo, site, other.
  folder = 'other',
}) {
  const id = useId()
  const [open, setOpen] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [note, setNote] = useState('')
  const [broken, setBroken] = useState(false)
  const [dragging, setDragging] = useState(false)
  const [linkOpen, setLinkOpen] = useState(false)
  const fileInput = useRef(null)
  const locked = useRef(false)
  const alive = useRef(true)
  const latestChange = useRef(onChange)
  latestChange.current = onChange
  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])
  useEffect(() => {
    setBroken(false)
  }, [value])
  useEffect(() => {
    onBusyChange?.(busy)
  }, [busy, onBusyChange])

  const upload = async (file) => {
    if (!file || locked.current || disabled) return
    setError('')
    setNote('')
    if (
      !TYPES.includes(file.type) &&
      !(file.type === '' && /\.(jpe?g|png|gif|webp)$/i.test(file.name))
    ) {
      setError(
        'Виберіть JPG, PNG, WebP або GIF. Інші формати не підтримуються.',
      )
      return
    }
    if (file.size > MAX_SOURCE_BYTES) {
      setError('Файл більший за 40 МБ. Виберіть інше фото.')
      return
    }
    locked.current = true
    setBusy(true)
    try {
      const packed = await compressImage(file)
      if (packed.file.size > MAX_BYTES) {
        throw new Error('Навіть після зменшення до 2560 px файл більший за 8 МБ. Виберіть інше фото.')
      }
      const result = await api.media.upload(packed.file, folder)
      const done = result.optimized
      if (alive.current && done) {
        const saved = file.size > done.after ? `${humanSize(file.size)} → ${humanSize(done.after)}` : humanSize(done.after)
        setNote(`Збережено в «${FOLDER_LABELS[result.folder] || 'Інше'}»: ${saved}, ${done.width}×${done.height}${done.psnr ? ` · без видимих втрат (${done.psnr} дБ)` : done.format === 'png' ? ' · без втрат' : ''}`)
      }
      if (alive.current) {
        latestChange.current(result.url)
        setLinkOpen(false)
      }
    } catch (err) {
      if (alive.current) setError(err.message)
    } finally {
      locked.current = false
      if (alive.current) setBusy(false)
      if (fileInput.current) fileInput.current.value = ''
    }
  }
  const paste = (event) => {
    const file = [...event.clipboardData.items]
      .find((item) => item.kind === 'file' && item.type.startsWith('image/'))
      ?.getAsFile()
    if (file) {
      event.preventDefault()
      upload(file)
    }
  }
  const blocked = busy || disabled

  return (
    <div
      className={`image-field ${dragging ? 'is-dragging' : ''}`}
      onPaste={paste}
      onDragOver={(e) => {
        if (!blocked) {
          e.preventDefault()
          setDragging(true)
        }
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(e) => {
        e.preventDefault()
        setDragging(false)
        if (!blocked) upload(e.dataTransfer.files?.[0])
      }}
    >
      <div className="image-field-heading">
        <span id={`${id}-label`}>{label}</span>
        {value && <span className="chip info">Додано</span>}
      </div>
      <ErrorBar error={error} />
      {note && <p className="image-field-hint" role="status">{note}</p>}
      {value ? (
        <div className="image-field-preview">
          <img
            key={value}
            src={value}
            alt="Попередній перегляд зображення"
            onError={() => setBroken(true)}
          />
          <div>
            <strong>
              {broken
                ? 'Попередній перегляд недоступний'
                : 'Зображення вибрано'}
            </strong>
            <p>{value}</p>
            {broken && (
              <small>
                Перевірте посилання або завантажте файл. Зовнішній сайт може
                блокувати перегляд.
              </small>
            )}
            <button
              type="button"
              className="btn ghost small"
              disabled={blocked}
              onClick={() => {
                setError('')
                onChange('')
              }}
            >
              Прибрати зображення
            </button>
          </div>
        </div>
      ) : (
        <button
          type="button"
          className="image-dropzone"
          disabled={blocked}
          onClick={() => fileInput.current?.click()}
        >
          <span className="image-drop-symbol" aria-hidden="true">
            ↑
          </span>
          <strong>
            {busy ? 'Завантажуємо зображення…' : 'Додати зображення'}
          </strong>
          <small>
            Перетягніть файл, вставте з буфера або натисніть для вибору
          </small>
        </button>
      )}
      <div className="image-field-actions">
        <button
          type="button"
          className="btn ghost small"
          onClick={() => fileInput.current?.click()}
          disabled={blocked}
        >
          {busy
            ? 'Завантажуємо…'
            : value
              ? 'Замінити файл'
              : 'Завантажити файл'}
        </button>
        <button
          type="button"
          className="btn ghost small"
          disabled={blocked}
          onClick={() => setOpen(true)}
        >
          Обрати зі сховища
        </button>
        <button
          type="button"
          className="btn ghost small"
          disabled={blocked}
          aria-expanded={linkOpen}
          onClick={() => setLinkOpen((v) => !v)}
        >
          За посиланням
        </button>
      </div>
      <input
        ref={fileInput}
        type="file"
        aria-label={`Завантажити: ${label}`}
        accept={TYPES.join(',')}
        hidden
        disabled={blocked}
        onChange={(e) => upload(e.target.files?.[0])}
      />
      {linkOpen && (
        <label className="image-link-input">
          <span>Пряме посилання на зображення</span>
          <input
            className="input"
            aria-label="Пряме посилання на зображення"
            type="text"
            inputMode="url"
            disabled={blocked}
            placeholder="https://example.com/photo.jpg"
            value={value || ''}
            onChange={(e) => {
              setError('')
              onChange(e.target.value.trim())
            }}
          />
          <small>
            Для зовнішнього посилання використовуйте JPG або PNG. WebP і GIF
            краще завантажити файлом.
          </small>
        </label>
      )}
      <p className="image-field-hint">
        {hint || `JPG, PNG, WebP або GIF. Стискається без видимих втрат і зберігається в папці «${FOLDER_LABELS[folder] || 'Інше'}».`}
      </p>
      {open && (
        <ImageLibrary
          folder={folder}
          onClose={() => setOpen(false)}
          onPick={(url) => {
            setError('')
            onChange(url)
            setOpen(false)
          }}
        />
      )}
    </div>
  )
}

function ImageLibrary({ onPick, onClose, folder }) {
  const bodyRef = useRef(null)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const [search, setSearch] = useState('')
  const [pack, setPack] = useState(folder || '')
  const [page, setPage] = useState(0)
  const [revision, setRevision] = useState(0)
  const [pending, setPending] = useState(null)
  const [service, setService] = useState(false)
  useEffect(() => {
    const dialog = bodyRef.current?.closest('[role="dialog"]')
    if (dialog && !dialog.contains(document.activeElement))
      dialog.focus({ preventScroll: true })
  }, [data, error])
  useEffect(() => {
    let alive = true
    setError('')
    setData(null)
    // Пошук іде по всьому сховищу, а не лише по відкритому паку.
    const params = { search, offset: page * 24, limit: 24, ...(pack && !search ? { folder: pack } : {}) }
    const timer = setTimeout(
      () =>
        api.media
          .list(params)
          .then((result) => {
            if (alive) setData(result)
          })
          .catch((err) => {
            if (alive) setError(err.message)
          }),
      search ? 200 : 0,
    )
    return () => {
      alive = false
      clearTimeout(timer)
    }
  }, [search, page, pack, revision])
  const choose = (key) => { setPack(key); setPage(0); setSearch('') }
  const remove = async (file) => {
    if (pending || !window.confirm(`Видалити файл «${file.name}» зі сховища?`))
      return
    setPending(file.path)
    setError('')
    try {
      await api.media.remove(file.path)
      setRevision((v) => v + 1)
    } catch (err) {
      setError(err.message)
    } finally {
      setPending(null)
    }
  }
  const packs = data?.folders || []
  return createPortal(
    <Modal
      title="Сховище зображень"
      className="image-library-modal"
      onClose={onClose}
      footer={
        <>
          <span className="muted">Знайдено: {data?.total ?? '…'}</span>
          <button
            type="button"
            className="btn ghost small"
            disabled={!page}
            onClick={() => setPage((v) => v - 1)}
          >
            Попередня
          </button>
          <button
            type="button"
            className="btn ghost small"
            disabled={!data?.has_more}
            onClick={() => setPage((v) => v + 1)}
          >
            Наступна
          </button>
        </>
      }
    >
      <div className="image-library-body" ref={bodyRef}>
        <div className="image-packs" role="tablist" aria-label="Папки сховища">
          <button type="button" role="tab" className="image-pack" aria-selected={!pack} onClick={() => choose('')}>
            <strong>Усі</strong>
            <small>{data ? `${data.storedTotal} · ${humanSize(data.totalBytes || 0)}` : '…'}</small>
          </button>
          {packs.map((item) => (
            <button key={item.key} type="button" role="tab" aria-selected={pack === item.key}
              className={'image-pack' + (item.key === folder ? ' is-own' : '') + (item.key === 'unsorted' ? ' is-warning' : '')}
              onClick={() => choose(item.key)}>
              <strong>{FOLDER_LABELS[item.key] || item.label}</strong>
              <small>{item.files} · {humanSize(item.bytes)}</small>
            </button>
          ))}
          {isAdmin() && (
            <button type="button" className="image-pack is-service" aria-expanded={service} onClick={() => setService((v) => !v)}>
              <strong>Діагностика</strong>
              <small>стиснути й розсортувати</small>
            </button>
          )}
        </div>
        {service && <MediaService onDone={() => setRevision((v) => v + 1)} />}
        <input
          className="input"
          type="search"
          aria-label="Пошук зображень"
          placeholder="Пошук у всьому сховищі…"
          value={search}
          onChange={(e) => {
            setSearch(e.target.value)
            setPage(0)
          }}
        />
        <ErrorBar error={error} />
        {error && (
          <button
            type="button"
            className="btn ghost small"
            onClick={() => setRevision((v) => v + 1)}
          >
            Повторити завантаження
          </button>
        )}
        {!data && !error ? (
          <Loading rows={3} />
        ) : (
          data && (
            !data.files.length ? (
              <Empty title={pack && !search ? `У папці «${FOLDER_LABELS[pack] || pack}» порожньо` : 'Зображень немає'}>
                {pack && !search ? 'Завантажте файл у поле або відкрийте іншу папку.' : 'Змініть пошук або завантажте новий файл.'}
              </Empty>
            ) : (
              <div className="image-library-grid">
                {data.files.map((file) => (
                  <article key={file.path || file.name}>
                    <button
                      type="button"
                      className="image-library-pick"
                      onClick={() => onPick(file.url)}
                      aria-label={`Вибрати ${file.name}`}
                    >
                      <img src={file.url} alt="" loading="lazy" />
                      <span>{file.name}</span>
                    </button>
                    <div>
                      <small>{humanSize(file.sizeBytes)}{!pack || search ? ` · ${FOLDER_LABELS[file.folder || 'unsorted']}` : ''}</small>
                      <button
                        type="button"
                        className="btn danger small"
                        disabled={pending !== null}
                        onClick={() => remove(file)}
                      >
                        Видалити
                      </button>
                    </div>
                  </article>
                ))}
              </div>
            )
          )
        )}
      </div>
    </Modal>,
    document.body,
  )
}

/** Діагностика сховища й обслуговування порціями (лише адміністратор). */
function MediaService({ onDone }) {
  const [report, setReport] = useState(null)
  const [error, setError] = useState('')
  const [run, setRun] = useState(null)
  const stop = useRef(false)
  const load = () => {
    setError('')
    return api.media.diagnostics().then(setReport).catch((err) => setError(err.message))
  }
  useEffect(() => {
    load()
    return () => { stop.current = true }
  }, [])
  const start = async () => {
    stop.current = false
    const total = { moved: 0, imported: 0, before: 0, after: 0, broken: 0, remaining: report?.pending ?? 0 }
    setRun({ ...total, active: true })
    setError('')
    try {
      for (let round = 0; round < 500 && !stop.current; round++) {
        const step = await api.media.reorganize(15)
        total.moved += step.moved
        total.imported += step.imported
        total.before += step.before
        total.after += step.after
        total.broken = step.broken.length
        total.remaining = step.remaining
        setRun({ ...total, active: true })
        if (step.done) break
      }
    } catch (err) {
      setError(err.message)
    } finally {
      setRun({ ...total, active: false })
      onDone()
      load()
    }
  }
  const rows = report && [
    ['Усього файлів', `${report.total.files} · ${humanSize(report.total.bytes)}`],
    ['Нерозсортовані (старі, без стискання)', `${report.unsorted.files} · ${humanSize(report.unsorted.bytes)}`, report.unsorted.files],
    ['Фото товарів лише в Telegram', report.telegram_only, report.telegram_only],
    ['Посилання на відсутні файли', report.missing_count, report.missing_count],
    ['Файли без жодного посилання', report.orphans_count],
    ['Завеликі (> 1,5 МБ або > 2560 px)', report.oversized_count, report.oversized_count],
    ['Пошкоджені', report.broken_count, report.broken_count],
    ['Дублікати (однаковий вміст)', report.duplicates_count],
  ]
  return (
    <section className="media-service" aria-label="Діагностика сховища">
      <ErrorBar error={error} />
      {!report ? <Loading rows={2} /> : (
        <>
          <dl className="media-service-grid">
            {rows.map(([label, value, warn]) => (
              <div key={label} className={warn ? 'is-warning' : ''}><dt>{label}</dt><dd>{value}</dd></div>
            ))}
          </dl>
          {report.missing_count > 0 && (
            <details>
              <summary>Відсутні файли ({report.missing_count})</summary>
              <ul>{report.missing.map((item) => <li key={item.url}><code>{item.url}</code> — {item.used_in.join(', ')}</li>)}</ul>
            </details>
          )}
          <p className="muted">
            «Стиснути й розсортувати» обробляє старі файли порціями: стискає без видимих втрат (PSNR ≥ 42 дБ, до 2560 px),
            кладе в папку за місцем використання (товари, категорії, блог, розсилки, промо, сайт) і переписує всі посилання
            в базі. Фото товарів, що були лише в Telegram, переносяться в «Товари». Сторінку можна не закривати — прогрес нижче.
          </p>
          <div className="row">
            <button type="button" className="btn primary small" disabled={run?.active || !report.pending} onClick={start}>
              {run?.active ? 'Обробляємо…' : report.pending ? `Стиснути й розсортувати (${report.pending})` : 'Усе розсортовано'}
            </button>
            {run?.active && <button type="button" className="btn ghost small" onClick={() => { stop.current = true }}>Зупинити після порції</button>}
            <button type="button" className="btn ghost small" disabled={run?.active} onClick={load}>Оновити звіт</button>
          </div>
          {run && (
            <p role="status" className="media-service-progress">
              Розсортовано: {run.moved} · з Telegram: {run.imported} · лишилось: {run.remaining}
              {run.before > 0 && ` · ${humanSize(run.before)} → ${humanSize(run.after)}`}
              {run.broken > 0 && ` · пошкоджених пропущено: ${run.broken}`}
            </p>
          )}
        </>
      )}
    </section>
  )
}
