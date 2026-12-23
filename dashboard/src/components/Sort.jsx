import { useCallback, useId } from 'react'
import { useSearchParams } from 'react-router-dom'
import { ariaSort, nextSort, parseSort } from '../sorting'

/**
 * Заголовок колонки, що сортує. Кнопка всередині th — так заголовок лишається
 * заголовком для читачів екрана, а aria-sort каже, за чим відсортовано.
 */
export function SortableTh({ label, field, sort, onSort, fallback = '', firstDir = 'desc', className = '' }) {
  const state = ariaSort(sort, field, fallback)
  const active = state !== 'none'
  const { dir } = parseSort(sort, fallback)
  const hint = active
    ? `${label}: відсортовано ${dir === 'asc' ? 'за зростанням' : 'за спаданням'}. Натисніть, щоб змінити напрям`
    : `Сортувати за «${label}»`
  return (
    <th className={`sortable ${className}`} aria-sort={state}>
      <button type="button" className={`sort-button ${active ? 'active' : ''}`} title={hint}
        onClick={() => onSort(nextSort(sort, field, { fallback, firstDir }))}>
        <span>{label}</span>
        <span className={`sort-icon ${active ? dir : ''}`} aria-hidden="true" />
      </button>
    </th>
  )
}

/** Вибір порядку для списків-карток і телефона, де заголовків таблиці немає. */
export function SortSelect({ value, onChange, options, label = 'Сортування', className = '', compact = false }) {
  const id = useId()
  const list = options.map(([optionValue, optionLabel]) => <option key={optionValue || 'default'} value={optionValue}>{optionLabel}</option>)
  // compact — для рядків інструментів без підписів над полями: підпис лише для читачів екрана.
  if (compact) {
    return <select className={`input sort-select ${className}`} aria-label={label} value={value} onChange={(event) => onChange(event.target.value)}>{list}</select>
  }
  return (
    <label className={`filter-field sort-select ${className}`} htmlFor={id}>
      <span>{label}</span>
      <select id={id} className="input" value={value} onChange={(event) => onChange(event.target.value)}>
        {list}
      </select>
    </label>
  )
}

/**
 * Порядок списку в адресі сторінки (?sort=…). allowed — допустимі значення;
 * будь-яке інше (стара закладка, ручне редагування) дає порядок за замовчуванням.
 */
export function useSortParam(allowed, key = 'sort') {
  const [params, setParams] = useSearchParams()
  const raw = params.get(key) || ''
  const value = allowed.includes(raw) ? raw : ''
  const set = useCallback((next) => {
    setParams((current) => {
      const updated = new URLSearchParams(current)
      if (next) updated.set(key, next)
      else updated.delete(key)
      return updated
    }, { replace: true })
  }, [setParams, key])
  return [value, set]
}
