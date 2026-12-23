import { useEffect, useId, useMemo, useRef, useState } from 'react'
import { NavLink, useLocation, useNavigate } from 'react-router-dom'
import { commandTargets, groupOfPath, navigationFor, searchCommands } from '../commerce'
import { SETTINGS_CATEGORIES } from '../settingsModel'
import { mountDialog } from './dialog'

const STORAGE_KEY = 'dashboard:nav:collapsed'

function readCollapsed() {
  try {
    const value = JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]')
    return Array.isArray(value) ? value.filter((item) => typeof item === 'string') : []
  } catch { return [] }
}

/**
 * Меню панелі з групами, які можна згорнути. Стан пам'ятаємо в браузері.
 * Група з відкритою зараз сторінкою завжди розгорнута, а згорнута група
 * показує суму лічильників (нові замовлення, непрочитані чати), щоб вони
 * не губились.
 */
export function SideNavigation({ role, badges }) {
  const { pathname } = useLocation()
  const [collapsed, setCollapsed] = useState(readCollapsed)
  const activeGroup = groupOfPath(role, pathname)
  const groups = navigationFor(role)
  const toggle = (id) => setCollapsed((current) => {
    const next = current.includes(id) ? current.filter((item) => item !== id) : [...current, id]
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify(next)) } catch { /* приватний режим */ }
    return next
  })
  return groups.map((group) => {
    const open = group.id === activeGroup || !collapsed.includes(group.id)
    const listId = `nav-group-${group.id}`
    const hidden = open ? 0 : group.items.reduce((sum, item) => sum + (item.badge ? Number(badges[item.badge]) || 0 : 0), 0)
    return (
      <section className={`nav-group ${open ? '' : 'collapsed'}`} key={group.id} aria-label={group.title}>
        <h2>
          <button type="button" className="nav-group-toggle" aria-expanded={open} aria-controls={listId}
            onClick={() => toggle(group.id)} disabled={group.id === activeGroup}
            title={group.id === activeGroup ? 'Тут відкрита поточна сторінка' : open ? 'Згорнути групу' : 'Розгорнути групу'}>
            <span>{group.title}</span>
            {hidden > 0 && <span className="badge">{hidden}</span>}
            <span className="nav-group-chevron" aria-hidden="true" />
          </button>
        </h2>
        <div id={listId} className="nav-group-items" hidden={!open}>
          {group.items.map((item) => (
            <NavLink key={item.to} to={item.to} end={item.end}>
              {item.label}
              {item.badge && badges[item.badge] > 0 && <span className="badge">{badges[item.badge]}</span>}
            </NavLink>
          ))}
        </div>
      </section>
    )
  })
}

/** Кнопка «Знайти розділ» + вікно швидкого переходу; Ctrl+K / ⌘K з будь-якої сторінки. */
export function CommandPalette({ role }) {
  const [open, setOpen] = useState(false)
  useEffect(() => {
    const onKey = (event) => {
      if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === 'k') {
        event.preventDefault()
        setOpen((value) => !value)
      }
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [])
  const mac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform || '')
  return (
    <>
      <button type="button" className="nav-search" onClick={() => setOpen(true)} aria-haspopup="dialog">
        <span>Знайти розділ</span>
        <kbd aria-label={mac ? 'Command K' : 'Control K'}>{mac ? '⌘K' : 'Ctrl K'}</kbd>
      </button>
      {open && <PaletteDialog role={role} onClose={() => setOpen(false)} />}
    </>
  )
}

function PaletteDialog({ role, onClose }) {
  const navigate = useNavigate()
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const dialogRef = useRef(null)
  const listRef = useRef(null)
  const closeRef = useRef(onClose)
  closeRef.current = onClose
  const listId = useId()
  const targets = useMemo(() => commandTargets(role, SETTINGS_CATEGORIES), [role])
  const results = useMemo(() => searchCommands(targets, query).slice(0, 12), [targets, query])
  useEffect(() => mountDialog(dialogRef.current, () => closeRef.current()), [])
  useEffect(() => { setActive(0) }, [query])
  useEffect(() => {
    listRef.current?.querySelector('[aria-selected="true"]')?.scrollIntoView?.({ block: 'nearest' })
  }, [active])
  const go = (target) => { if (!target) return; onClose(); navigate(target.to) }
  const onKeyDown = (event) => {
    if (event.key === 'ArrowDown') { event.preventDefault(); setActive((index) => Math.min(results.length - 1, index + 1)) }
    else if (event.key === 'ArrowUp') { event.preventDefault(); setActive((index) => Math.max(0, index - 1)) }
    else if (event.key === 'Enter') { event.preventDefault(); go(results[active]) }
  }
  const optionId = (index) => `${listId}-${index}`
  return (
    <div className="overlay palette-overlay" onMouseDown={(event) => event.target === event.currentTarget && onClose()}>
      <div className="modal palette" ref={dialogRef} tabIndex={-1} role="dialog" aria-modal="true" aria-label="Знайти розділ">
        <input
          className="palette-input" autoFocus type="search" value={query} onChange={(event) => setQuery(event.target.value)}
          onKeyDown={onKeyDown} placeholder="Розділ або дія: замовлення, промокод, доставка…"
          role="combobox" aria-expanded="true" aria-controls={listId} aria-autocomplete="list"
          aria-activedescendant={results.length ? optionId(active) : undefined} aria-label="Пошук розділу"
        />
        <ul className="palette-results" id={listId} role="listbox" ref={listRef} aria-label="Розділи">
          {results.map((target, index) => (
            <li key={target.to} id={optionId(index)} role="option" aria-selected={index === active}
              onMouseEnter={() => setActive(index)} onMouseDown={(event) => { event.preventDefault(); go(target) }}>
              <span className="palette-label">{target.label}</span>
              <span className="palette-group">{target.group}</span>
            </li>
          ))}
        </ul>
        {!results.length && <p className="palette-empty" role="status">Нічого не знайдено. Спробуйте інше слово.</p>}
        <p className="palette-hint faint">↑ ↓ — вибір, Enter — перейти, Esc — закрити</p>
      </div>
    </div>
  )
}
