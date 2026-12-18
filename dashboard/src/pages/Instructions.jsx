import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useSearchParams } from 'react-router-dom'

import { isAdmin, isSysadmin } from '../api'
import { APP_VERSION } from '../version'
import { PageHeader } from '../components/page'
import { GROUPS, blockAnchor, guidesFor, searchGuides } from '../guides'
import { decodeSku } from '../skuCode'

/* Інструкції панелі. Тексти — у src/guides.js; тут лише подача.
 *
 * Розділи адміністраторів менеджер не бачить, щоб не шукати кнопок, яких
 * у нього немає. Сторінки ведуть сюди з ?topic=<key> (UI-028); розділ, який
 * роль не бачить, падає на перший доступний.
 */

const scrollTo = (el) => el?.scrollIntoView?.({ behavior: 'smooth', block: 'start' })

export default function Instructions() {
  const admin = isAdmin()
  const sysadmin = isSysadmin()
  const guides = useMemo(() => guidesFor({ admin, sysadmin }), [admin, sysadmin])
  const [params, setParams] = useSearchParams()
  const requested = params.get('topic')
  const open = guides.some((g) => g.key === requested) ? requested : guides[0]?.key
  const guide = guides.find((g) => g.key === open)
  const [query, setQuery] = useState('')
  const [zoomed, setZoomed] = useState(null)
  const mainRef = useRef(null)

  // На вузькому екрані навігація — стрічка: активний розділ має бути видно.
  useEffect(() => {
    document.querySelector(`.guide-nav-item[data-topic="${open}"]`)?.scrollIntoView?.({ block: 'nearest', inline: 'center' })
  }, [open])

  const hits = useMemo(() => searchGuides(guides, query), [guides, query])
  const searching = query.trim().length > 1

  const go = (key, anchor) => {
    setParams({ topic: key }, { replace: true })
    setQuery('')
    // Після зміни розділу DOM ще старий — гортаємо на наступному кадрі.
    requestAnimationFrame(() => scrollTo(anchor ? document.getElementById(anchor) : mainRef.current))
  }

  const index = guides.findIndex((g) => g.key === open)
  const prev = guides[index - 1]
  const next = guides[index + 1]

  return (
    <>
      <PageHeader
        title="Інструкції"
        description={<>Як користуватися панеллю. Версія {APP_VERSION} · {sysadmin ? 'показано всі розділи' : 'показано розділи, доступні вашій ролі'}</>}
      />

      <div className="guide-layout">
        <aside className="guide-nav" aria-label="Розділи інструкції">
          <input
            className="input guide-search" type="search" value={query} placeholder="Пошук: ТТН, бонуси, артикул…"
            aria-label="Пошук в інструкції" onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => { if (e.key === 'Escape') setQuery('') }}
          />
          <div className="guide-nav-groups">
          {GROUPS.map((group) => {
            const items = guides.filter((g) => g.group === group.key)
            if (!items.length) return null
            return (
              <div className="guide-nav-group" key={group.key}>
                <p className="guide-nav-title">{group.title}</p>
                {items.map((g) => (
                  <button
                    key={g.key} type="button" data-topic={g.key}
                    className={`guide-nav-item${g.key === open && !searching ? ' active' : ''}`}
                    aria-current={g.key === open ? 'page' : undefined}
                    onClick={() => go(g.key)}
                  >
                    <span aria-hidden="true">{g.icon}</span>
                    <span className="guide-nav-label">{g.title}</span>
                    {g.audience && <span className="guide-role">{g.audience === 'sysadmin' ? 'сист.' : 'адм.'}</span>}
                  </button>
                ))}
              </div>
            )
          })}
          </div>
        </aside>

        <div className="guide-main" ref={mainRef}>
          {searching ? (
            <SearchResults query={query} hits={hits} onPick={go} />
          ) : guide && (
            <article className="guide-article" key={guide.key} aria-labelledby="guide-title">
              <header className="guide-hero">
                <span className="guide-hero-icon" aria-hidden="true">{guide.icon}</span>
                <div className="guide-hero-text">
                  <h2 id="guide-title">{guide.title}</h2>
                  <p>{guide.lead}</p>
                  {guide.audience && (
                    <p className="guide-audience">
                      {guide.audience === 'sysadmin' ? 'Бачить лише системний адміністратор' : 'Бачать адміністратори'}
                    </p>
                  )}
                </div>
                {guide.route && <Link className="btn ghost small guide-open" to={guide.route}>Відкрити розділ →</Link>}
              </header>

              <Contents guide={guide} />

              {guide.blocks.map((block, i) => (
                <Block key={i} id={blockAnchor(guide, i)} block={block} onZoom={setZoomed} />
              ))}

              <nav className="guide-pager" aria-label="Сусідні розділи">
                {prev
                  ? <button type="button" className="guide-pager-link" onClick={() => go(prev.key)}><small>← Попередній</small>{prev.icon} {prev.title}</button>
                  : <span />}
                {next && <button type="button" className="guide-pager-link next" onClick={() => go(next.key)}><small>Наступний →</small>{next.icon} {next.title}</button>}
              </nav>
            </article>
          )}

          <p className="faint guide-footnote">
            Не знайшли відповіді — запитайте адміністратора. Якщо питання повторюється
            у кількох людей, його варто додати сюди.
          </p>
        </div>
      </div>

      {zoomed && <Lightbox shot={zoomed} onClose={() => setZoomed(null)} />}
    </>
  )
}

function Contents({ guide }) {
  const items = guide.blocks.map((b, i) => [b.h, blockAnchor(guide, i)]).filter(([h]) => h)
  if (items.length < 3) return null
  return (
    <nav className="guide-toc" aria-label="Зміст розділу">
      {items.map(([h, id]) => (
        <a key={id} href={`#${id}`} onClick={(e) => { e.preventDefault(); scrollTo(document.getElementById(id)) }}>{h}</a>
      ))}
    </nav>
  )
}

function Block({ id, block, onZoom }) {
  if (block.shot && !block.h) return <Screenshot shot={block.shot} onZoom={onZoom} />
  return (
    <section className="guide-block" id={id}>
      {block.h && <h3>{block.h}</h3>}
      {block.p && <p>{block.p}</p>}
      {block.steps && <ol className="guide-steps">{block.steps.map((s) => <li key={s}>{s}</li>)}</ol>}
      {block.list && <ul className="guide-list">{block.list.map((s) => <li key={s}>{s}</li>)}</ul>}
      {block.table && (
        <div className="table-wrap guide-table" tabIndex={0} role="region" aria-label={block.h || block.table.head.join(", ")}>
          <table>
            <thead><tr>{block.table.head.map((h) => <th key={h} scope="col">{h}</th>)}</tr></thead>
            <tbody>
              {block.table.rows.map((row) => (
                <tr key={row[0]}>{row.map((cell, i) => i === 0 ? <th scope="row" key={i}>{cell}</th> : <td key={i}>{cell}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {block.widget === 'sku' && <SkuDecoder />}
      {block.tip && <p className="guide-note tip"><strong>Порада.</strong> {block.tip}</p>}
      {block.warn && <p className="guide-note warn"><strong>Зверніть увагу.</strong> {block.warn}</p>}
      {block.shot && <Screenshot shot={block.shot} onZoom={onZoom} />}
    </section>
  )
}

/* Скріншоти зроблені на демо-даних. Якщо файлу немає (збірка без
 * public/guide), зникає лише картинка з підписом — текст лишається. */
function Screenshot({ shot, onZoom }) {
  const [missing, setMissing] = useState(false)
  if (missing) return null
  return (
    <figure className="guide-shot">
      <button type="button" className="guide-shot-frame" onClick={() => onZoom(shot)} aria-label={`Збільшити: ${shot.alt}`}>
        <img src={shot.src} alt={shot.alt} loading="lazy" decoding="async" onError={() => setMissing(true)} />
      </button>
      {shot.caption && <figcaption>{shot.caption}</figcaption>}
    </figure>
  )
}

function Lightbox({ shot, onClose }) {
  const closeRef = useRef(null)
  useEffect(() => {
    closeRef.current?.focus()
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <div className="guide-lightbox" role="dialog" aria-modal="true" aria-label={shot.alt} onClick={onClose}>
      <img src={shot.src} alt={shot.alt} onClick={(e) => e.stopPropagation()} />
      <button ref={closeRef} type="button" className="btn small guide-lightbox-close" onClick={onClose}>Закрити ✕</button>
    </div>
  )
}

function SearchResults({ query, hits, onPick }) {
  return (
    <section className="guide-results" aria-live="polite">
      <h2>{hits.length ? `Знайдено: ${hits.length}` : 'Нічого не знайдено'}</h2>
      {!hits.length && <p className="faint">Спробуйте інше слово: «накладна», «бонуси», «артикул», «пароль».</p>}
      {hits.map(({ guide, block, index }) => (
        <button key={`${guide.key}-${index}`} type="button" className="guide-hit"
                onClick={() => onPick(guide.key, blockAnchor(guide, index))}>
          <small>{guide.icon} {guide.title}</small>
          <strong>{block.h}</strong>
          <span>{snippet(block, query)}</span>
        </button>
      ))}
    </section>
  )
}

function snippet(block, query) {
  const text = [block.p, ...(block.steps || []), ...(block.list || []), block.tip, block.warn,
    ...(block.table ? block.table.rows.flat() : [])].filter(Boolean).join(' ')
  const first = query.trim().toLowerCase().split(/\s+/)[0]
  const word = first.length > 5 ? first.slice(0, -2) : first
  const at = Math.max(0, text.toLowerCase().indexOf(word) - 50)
  return (at > 0 ? '…' : '') + text.slice(at, at + 170) + (at + 170 < text.length ? '…' : '')
}

/* Інтерактивна розшифровка артикула: та сама перевірка, що на сервері. */
const SKU_SAMPLE = 'ELF-0012-004571-4'

function SkuDecoder() {
  const [value, setValue] = useState(SKU_SAMPLE)
  const info = decodeSku(value)
  return (
    <div className="sku-decoder">
      <label className="sku-decoder-field">
        <span>Вставте артикул</span>
        <input className="input mono" value={value} spellCheck={false} aria-label="Артикул для перевірки"
               onChange={(e) => setValue(e.target.value)} placeholder={SKU_SAMPLE} />
      </label>
      {info ? (
        <>
          <div className="sku-parts" aria-label="Частини артикула">
            <span className="sku-part"><b>ELF</b><small>магазин</small></span>
            <span className="sku-part group"><b>{info.group}</b><small>{info.groupId ? `категорія №${info.groupId}` : 'без групи'}</small></span>
            <span className="sku-part number"><b>{info.number}</b><small>товар №{info.productId}</small></span>
            <span className={`sku-part digit ${info.valid ? 'ok' : 'bad'}`}><b>{info.digit}</b><small>контроль</small></span>
          </div>
          <p className={`sku-verdict ${info.valid ? 'ok' : 'bad'}`} role="status">
            {info.valid
              ? <>✓ Артикул коректний: <span className="mono">{info.canonical}</span></>
              : <>✕ Контрольна цифра не збігається: має бути {info.expected}. Найімовірніше, помилка в одній із цифр.</>}
          </p>
        </>
      ) : (
        <p className="sku-verdict bad" role="status">
          {value.trim()
            ? '✕ Це не стандарт ELF-ГГГГ-НННННН-К. Якщо це старий артикул товару, пошук у каталозі все одно знайде товар.'
            : 'Впишіть артикул, щоб розшифрувати його.'}
        </p>
      )}
    </div>
  )
}
