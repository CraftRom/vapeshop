import { useState } from 'react'
import { api, isAdmin } from '../../api'
import { ErrorBar, Field, Modal, confirmPurge, useToast } from '../ui'
import RichTextEditor from '../RichTextEditor'

function GroupForm({ group, kind, categories, onClose, onSaved }) {
  const [form, setForm] = useState({ name: '', description: '', category_id: '', sort_order: 0, is_active: true, show_on_site: true, show_in_miniapp: true, seo_title: '', seo_description: '', ...group })
  const [busy, setBusy] = useState(false), [error, setError] = useState('')
  const client = kind === 'sub' ? api.subcategories : api.categories
  const set = (key) => (event) => setForm((old) => ({ ...old, [key]: event.target.type === 'checkbox' ? event.target.checked : event.target.value }))
  const save = async (event) => {
    event.preventDefault(); if (busy) return
    setBusy(true); setError('')
    const payload = { name: form.name.trim(), description: form.description || null, sort_order: Number(form.sort_order), is_active: form.is_active, show_on_site: form.show_on_site, show_in_miniapp: form.show_in_miniapp, seo_title: (form.seo_title || '').trim(), seo_description: (form.seo_description || '').trim() }
    if (kind === 'sub') payload.category_id = form.category_id ? Number(form.category_id) : null
    try { await (group?.id ? client.update(group.id, payload) : client.create(payload)); await onSaved(); onClose() }
    catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  const title = group?.id ? `Редагувати ${kind === 'sub' ? 'субкатегорію' : 'категорію'}` : `Нова ${kind === 'sub' ? 'субкатегорія' : 'категорія'}`
  const [initial] = useState(() => JSON.stringify(form))
  const dirty = JSON.stringify(form) !== initial
  // Довгий текст легко втратити випадковим кліком повз вікно чи Esc.
  const close = () => { if (busy) return; if (!dirty || window.confirm('Закрити без збереження? Зміни буде втрачено.')) onClose() }
  const shortcut = (event) => { if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') { event.preventDefault(); event.currentTarget.requestSubmit() } }
  const name = form.name.trim() || 'Назва'
  const parentName = categories.find((c) => c.id === Number(form.category_id))?.name
  return <Modal className="product-editor-modal editor-modal" title={title} onClose={close} footer={<><small className="faint editor-modal-note">{dirty ? 'Є незбережені зміни · Ctrl+S — зберегти' : 'Змін немає'}</small><button className="btn ghost" onClick={close} disabled={busy}>Скасувати</button><button className="btn" type="submit" form="catalog-group-form" disabled={busy || !form.name.trim()}>{busy ? 'Зберігаємо…' : 'Зберегти'}</button></>}>
    <form id="catalog-group-form" onSubmit={save} onKeyDown={shortcut} className="product-editor group-editor">
      <div className="product-editor-main stack">
        <ErrorBar error={error} />
        <Field label="Назва"><input className="input" aria-label="Назва групи" maxLength={128} required autoFocus value={form.name} onChange={set('name')} /></Field>
        {kind === 'sub' && <Field label="Батьківська категорія" hint="При переміщенні субкатегорії категорія її товарів узгоджується автоматично"><select className="input" aria-label="Батьківська категорія" value={form.category_id ?? ''} onChange={set('category_id')}><option value="">Без батьківської категорії</option>{categories.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></Field>}
        <RichTextEditor label="Текст сторінки на сайті й у Mini App" previewTitle={form.name} value={form.description || ''} onChange={(value) => setForm((old) => ({ ...old, description: value }))} rows={16} maxLength={20000} hint={kind === 'sub' ? 'Показується під товарами, коли покупець обирає цю субкатегорію. ## — заголовок, **жирний**, *курсив*, - список.' : 'Показується під товарами категорії на сайті й у Mini App, довгий текст згортається. У боті — лише перший абзац.'} />
      </div>
      <aside className="product-editor-side" aria-label="Налаштування групи">
        <fieldset className="group-channels"><legend className="group-channels-title">Де показувати</legend><label className="catalog-check"><input type="checkbox" checked={form.is_active} onChange={set('is_active')} />Група активна</label><label className="catalog-check"><input type="checkbox" checked={form.show_in_miniapp} disabled={!form.is_active} onChange={set('show_in_miniapp')} />Показувати в Mini App і боті</label><label className="catalog-check"><input type="checkbox" checked={form.show_on_site} disabled={!form.is_active} onChange={set('show_on_site')} />Показувати на сайті</label><small className="faint">Вимкнений канал ховає там групу й усі її товари. Самі товари не змінюються.</small></fieldset>
        <Field label="Порядок" hint="Менше число — вище в списку"><input className="input" aria-label="Порядок групи" type="number" value={form.sort_order} onChange={set('sort_order')} /></Field>
        <div className="stack group-seo"><strong>SEO сторінки {kind === 'sub' ? 'субкатегорії' : 'категорії'} <small className="faint">необовʼязково</small></strong><Field label="SEO-заголовок" hint={`Порожньо — «${kind === 'sub' ? `${name} — ${parentName || 'Категорія'}` : name} | Vaporka»`}><input className="input" aria-label="SEO-заголовок категорії" maxLength={120} value={form.seo_title || ''} onChange={set('seo_title')} /></Field><Field label="SEO-опис" hint="Порожньо — перший абзац тексту, а без тексту — автоопис: кількість позицій і ціна «від». До ~160 символів"><textarea className="input seo-description-input" aria-label="SEO-опис категорії" maxLength={300} value={form.seo_description || ''} onChange={set('seo_description')} /></Field>{kind === 'sub' && <small className="faint">Субкатегорія з товарами на сайті має власну сторінку: /catalog/категорія/субкатегорія. Вона потрапляє в sitemap.</small>}</div>
      </aside>
    </form>
  </Modal>
}
export default function TaxonomyManager({ categories, subcategories, onClose, onChanged }) {
  const [editing, setEditing] = useState(null), [busy, setBusy] = useState('')
  const notify = useToast()
  const remove = async (group, kind, purge) => {
    const label = kind === 'sub' ? 'Субкатегорія' : 'Категорія'
    const warning = `Пов’язані товари: ${group.products_count}. ${purge ? 'Вони будуть видалені назавжди.' : 'Вони будуть приховані.'} Історія замовлень збережеться.`
    if (!(purge ? confirmPurge(group.name, warning) : confirm(`${label} «${group.name}»: приховати? ${warning}`))) return
    setBusy(`${kind}:${group.id}`)
    try { await (kind === 'sub' ? api.subcategories : api.categories)[purge ? 'purge' : 'remove'](group.id); await onChanged(); notify(purge ? 'Групу видалено' : 'Групу приховано') }
    catch (err) { notify(err.message, 'bad') } finally { setBusy('') }
  }
  const section = (title, rows, kind) => <section className="catalog-form-section"><div className="catalog-block-head"><h3>{title}</h3><button className="btn small" onClick={() => setEditing({ kind, group: null })}>{kind === 'sub' ? 'Нова субкатегорія' : 'Нова категорія'}</button></div>{!rows.length && <p className="muted">Поки немає. Товари можуть існувати без груп.</p>}<div className="taxonomy-list">{rows.map((group) => <article className="taxonomy-row" key={group.id}><div><strong>{group.name}</strong><div className="muted">{kind === 'sub' && `${group.category_name || 'Без батьківської категорії'} · `}{group.products_count} товарів · {group.is_active ? 'Активна' : 'Прихована'}</div>{group.is_active && <div className="catalog-flags"><span className={'chip ' + (group.show_in_miniapp !== false ? 'ok' : '')}>Mini App і бот: {group.show_in_miniapp !== false ? 'так' : 'ні'}</span><span className={'chip ' + (group.show_on_site !== false ? 'ok' : '')}>Сайт: {group.show_on_site !== false ? 'так' : 'ні'}</span></div>}</div><div className="row"><button className="btn ghost small" onClick={() => setEditing({ kind, group })}>Змінити</button><button className="btn ghost small" disabled={Boolean(busy)} onClick={() => remove(group, kind, false)}>Приховати</button>{isAdmin() && <button className="btn danger small" disabled={Boolean(busy)} onClick={() => remove(group, kind, true)}>Стерти</button>}</div></article>)}</div></section>
  return <><Modal title="Категорії та субкатегорії" onClose={onClose} footer={<button className="btn ghost" onClick={onClose}>Закрити</button>}><div className="taxonomy-manager"><p className="muted">Категорії об’єднують субкатегорії. Субкатегорії й товари можуть існувати самостійно.</p>{section('Категорії', categories, 'root')}{section('Субкатегорії', subcategories, 'sub')}</div></Modal>{editing && <GroupForm group={editing.group} kind={editing.kind} categories={categories} onClose={() => setEditing(null)} onSaved={onChanged} />}</>
}
