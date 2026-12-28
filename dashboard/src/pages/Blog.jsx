import { useEffect, useRef, useState } from 'react'

import { api } from '../api'
import { Empty, ErrorBar, Field, Loading, useToast } from '../components/ui'
import ImageField from '../components/ImageField'
import MarkdownPreview from '../components/MarkdownPreview'
import { PageHeader } from '../components/page'
import { StateBadge } from '../components/StateBadge'
import './blog.css'

// Блог сайту Vaporka (за зразком панелі ACCORD): чернетки, відкладена
// публікація, рубрики, SEO-поля, оптимістичне блокування версією.
const blank = () => ({ title: '', slug: '', excerpt: '', rubric: '', body: '', cover_url: '', cover_alt: '', author_name: 'Редакція Vaporka',
  status: 'draft', published_at: '', seo_title: '', seo_description: '', focus_keyword: '', noindex: false })
const date = (value) => value ? new Intl.DateTimeFormat('uk-UA', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date(value)) : '—'
function localDate(value) {
  if (!value) return ''
  const parsed = new Date(/(?:Z|[+-]\d{2}:\d{2})$/i.test(value) ? value : value + 'Z')
  return new Date(parsed.getTime() - parsed.getTimezoneOffset() * 60000).toISOString().slice(0, 16)
}
function formOf(post) {
  return { title: post.title, slug: post.slug, excerpt: post.excerpt || '', rubric: post.rubric || '', body: post.body || '',
    cover_url: post.cover_url || '', cover_alt: post.cover_alt || '', author_name: post.author_name, status: post.status,
    published_at: localDate(post.published_at), seo_title: post.seo_title || '', seo_description: post.seo_description || '',
    focus_keyword: post.focus_keyword || '', noindex: Boolean(post.noindex), version: post.version }
}
export function postState(post) {
  if (post.status === 'published') return post.published_at && new Date(post.published_at) > new Date() ? ['Заплановано', 'warning'] : ['Опубліковано', 'success']
  return post.status === 'archived' ? ['Архів', 'neutral'] : ['Чернетка', 'neutral']
}

function Editor({ post, siteUrl, onClose, onSaved, onDeleted }) {
  const [form, setForm] = useState(() => post ? formOf(post) : blank())
  const [base, setBase] = useState(() => JSON.stringify(post ? formOf(post) : blank()))
  const [busy, setBusy] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState('')
  const [conflict, setConflict] = useState(false)
  const [backup, setBackup] = useState('')
  const [preview, setPreview] = useState(false)
  const text = useRef(null)
  const dirty = JSON.stringify(form) !== base
  useEffect(() => {
    if (!dirty) return
    const guard = (event) => { event.preventDefault(); event.returnValue = '' }
    window.addEventListener('beforeunload', guard)
    return () => window.removeEventListener('beforeunload', guard)
  }, [dirty])
  const set = (key, value) => setForm((old) => ({ ...old, [key]: value }))
  const close = () => { if (!busy && (!dirty || window.confirm('Є незбережені зміни. Закрити редактор?'))) onClose() }
  function insert(before, after = '') {
    const start = text.current?.selectionStart ?? form.body.length
    const end = text.current?.selectionEnd ?? start
    set('body', form.body.slice(0, start) + before + form.body.slice(start, end) + after + form.body.slice(end))
    requestAnimationFrame(() => text.current?.focus())
  }
  async function save(event) {
    event.preventDefault()
    if (busy || uploading) return
    setBusy(true); setError(''); setConflict(false)
    try {
      const payload = { ...form, published_at: form.published_at ? new Date(form.published_at).toISOString() : null }
      const result = post ? await api.blog.update(post.id, payload) : await api.blog.create(payload)
      const next = formOf(result)
      setForm(next); setBase(JSON.stringify(next)); onSaved(result)
    } catch (err) { setError(err.message); setConflict(err.status === 409 && /змінено/.test(err.message)) } finally { setBusy(false) }
  }
  async function reload() {
    setBusy(true)
    try {
      const current = await api.blog.post(post.id)
      setBackup(form.body); setForm(formOf(current)); setBase(JSON.stringify(formOf(current))); setConflict(false)
      setError('Завантажено поточну версію. Ваш попередній текст збережено нижче для порівняння.')
    } catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  async function remove() {
    if (!window.confirm(`Видалити статтю «${post.title}»? Її адреса перестане відкриватися.`)) return
    setBusy(true)
    try { await api.blog.remove(post.id); onDeleted() } catch (err) { setError(err.message); setBusy(false) }
  }
  const live = post && post.status === 'published' && post.published_at && new Date(post.published_at) <= new Date()
  return <section className="blog-admin-editor">
    <PageHeader title={post ? 'Редагувати статтю' : 'Нова стаття'} description="Збереження чернетки не публікує статтю на сайті."
      actions={<>{live && siteUrl && <a className="btn ghost" href={`${siteUrl}/blog/${encodeURIComponent(post.slug)}`} target="_blank" rel="noopener noreferrer">На сайті</a>}<button className="btn" disabled={busy} onClick={close}>До публікацій</button></>} />
    <ErrorBar error={error} />{conflict && post && <button className="btn" disabled={busy} onClick={reload}>Завантажити поточну версію та зберегти мій текст окремо</button>}
    <form onSubmit={save}><fieldset disabled={busy} className="blog-editor-fields"><div>
      <div className="blog-editor-main">
        <Field label="Заголовок"><input aria-label="Заголовок" className="input" required minLength={3} maxLength={200} value={form.title} onChange={(e) => set('title', e.target.value)} /></Field>
        <Field label="Короткий опис" hint="У списку статей і в описі сторінки для пошуку."><textarea aria-label="Короткий опис" className="input" maxLength={500} rows={3} value={form.excerpt} onChange={(e) => set('excerpt', e.target.value)} /></Field>
        <div className="blog-editor-toolbar"><button type="button" className={'btn' + (!preview ? ' primary' : '')} aria-pressed={!preview} onClick={() => setPreview(false)}>Текст</button><button type="button" className={'btn' + (preview ? ' primary' : '')} aria-pressed={preview} onClick={() => setPreview(true)}>Попередній перегляд</button></div>
        {preview ? <div className="blog-editor-preview"><h2>{form.title || 'Заголовок статті'}</h2><MarkdownPreview body={form.body} /></div> : <>
          <div className="blog-format-tools" aria-label="Форматування">
            <button type="button" onClick={() => insert('\n## ')}>Підзаголовок</button>
            <button type="button" onClick={() => insert('**', '**')}>Жирний</button>
            <button type="button" onClick={() => insert('*', '*')}>Курсив</button>
            <button type="button" onClick={() => insert('\n- ')}>Список</button>
            <button type="button" onClick={() => insert('[', '](https://)')}>Посилання</button>
            <button type="button" onClick={() => insert('[', '](/catalog)')}>Посилання на каталог</button>
            <button type="button" onClick={() => insert('\n> ')}>Цитата</button>
          </div>
          <Field label="Текст статті" hint="Markdown. Підзаголовки ## стають змістом статті на сайті. HTML і скрипти не виконуються.">
            <textarea aria-label="Текст статті" ref={text} className="input blog-source" maxLength={100000} rows={24} value={form.body} onChange={(e) => set('body', e.target.value)} />
          </Field>
          <p className="muted">{form.body.length} / 100000</p>
        </>}
      </div>
      <aside className="blog-editor-side">
        <Field label="Стан"><select aria-label="Стан" className="input" value={form.status} onChange={(e) => set('status', e.target.value)}><option value="draft">Чернетка</option><option value="published">Опублікувати</option><option value="archived">Архів</option></select></Field>
        <Field label="Дата публікації" hint="Місцевий час. Майбутня дата відкладе публікацію; порожнє — зараз."><input aria-label="Дата публікації" className="input" type="datetime-local" value={form.published_at} onChange={(e) => set('published_at', e.target.value)} /></Field>
        <Field label="Рубрика" hint="Поради, Новини, Огляди… Читач фільтрує статті за рубрикою."><input aria-label="Рубрика" className="input" maxLength={60} value={form.rubric} onChange={(e) => set('rubric', e.target.value)} /></Field>
        <Field label="Адреса статті" hint="Порожньо — з заголовка. Стара адреса після зміни переадресовує на нову."><input aria-label="Адреса статті" className="input" maxLength={180} value={form.slug} onChange={(e) => set('slug', e.target.value)} /></Field>
        <Field label="Автор / підпис"><input aria-label="Автор / підпис" className="input" required maxLength={120} value={form.author_name} onChange={(e) => set('author_name', e.target.value)} /></Field>
        <ImageField folder="blog" label="Обкладинка" value={form.cover_url} onChange={(value) => set('cover_url', value)} disabled={busy} onBusyChange={setUploading} />
        {form.cover_url && <Field label="Опис обкладинки (alt)"><input aria-label="Опис обкладинки (alt)" className="input" maxLength={200} value={form.cover_alt} onChange={(e) => set('cover_alt', e.target.value)} /></Field>}
        <Field label="SEO-заголовок" hint="Порожньо — заголовок статті."><input aria-label="SEO-заголовок" className="input" maxLength={120} value={form.seo_title} onChange={(e) => set('seo_title', e.target.value)} /></Field>
        <Field label="SEO-опис" hint="Порожньо — короткий опис. Оптимально 70–160 символів."><textarea aria-label="SEO-опис" className="input" rows={3} maxLength={300} value={form.seo_description} onChange={(e) => set('seo_description', e.target.value)} /></Field>
        <Field label="Ключове слово" hint="Головний пошуковий запит статті — потрапляє в keywords розмітки Article."><input aria-label="Ключове слово" className="input" maxLength={80} value={form.focus_keyword} onChange={(e) => set('focus_keyword', e.target.value)} /></Field>
        <label className="catalog-check"><input type="checkbox" checked={form.noindex} onChange={(e) => set('noindex', e.target.checked)} />Не індексувати — стаття доступна за посиланням, але її немає в пошуку, sitemap і RSS</label>
        <button type="submit" className="btn primary" disabled={busy || uploading}>{busy ? 'Зберігаємо…' : form.status === 'draft' ? 'Зберегти чернетку' : form.status === 'archived' ? 'Зберегти в архіві' : form.published_at && new Date(form.published_at) > new Date() ? 'Запланувати публікацію' : 'Зберегти й опублікувати'}</button>
        {post && <button type="button" className="btn ghost danger" disabled={busy} onClick={remove}>Видалити статтю</button>}
      </aside>
    </div></fieldset></form>
    {backup && <section className="blog-recovery"><h2>Ваш попередній незбережений текст</h2><p>Порівняйте з поточною версією й перенесіть потрібні зміни в редактор.</p><textarea className="input blog-source" readOnly value={backup} rows={10} aria-label="Попередній текст" /></section>}
  </section>
}

const LIMIT = 20

export default function Blog() {
  const notify = useToast()
  const [data, setData] = useState(null)
  const [q, setQ] = useState('')
  const [search, setSearch] = useState('')
  const [status, setStatus] = useState('')
  const [page, setPage] = useState(0)
  const [editor, setEditor] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const [revision, setRevision] = useState(0)
  const [siteUrl, setSiteUrl] = useState('')
  const [blogEnabled, setBlogEnabled] = useState(null)
  const [toggling, setToggling] = useState(false)
  useEffect(() => { api.settings.get().then((s) => { setSiteUrl((s.site_url || '').replace(/\/$/, '')); setBlogEnabled(s.blog_enabled !== false) }).catch(() => {}) }, [])
  async function toggleBlog() {
    setToggling(true)
    try { const saved = await api.settings.update({ blog_enabled: !blogEnabled }); setBlogEnabled(saved.blog_enabled !== false); notify(saved.blog_enabled !== false ? 'Блог увімкнено на сайті' : 'Блог вимкнено на сайті') }
    catch (err) { notify(err.message, 'bad') } finally { setToggling(false) }
  }
  useEffect(() => { const timer = setTimeout(() => { setSearch(q.trim()); setPage(0) }, 300); return () => clearTimeout(timer) }, [q])
  useEffect(() => {
    let active = true
    setData(null); setError('')
    api.blog.posts({ q: search, status, limit: LIMIT, offset: page * LIMIT })
      .then((result) => { if (active) setData(result) })
      .catch((err) => { if (active) setError(err.message) })
    return () => { active = false }
  }, [search, status, page, revision])
  async function open(id) {
    setBusy(true); setError('')
    try { setEditor(await api.blog.post(id)) } catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  if (editor) return <div className="blog-admin"><Editor key={editor.id || 'new'} post={editor.id ? editor : null} siteUrl={siteUrl}
    onClose={() => setEditor(null)}
    onSaved={(saved) => { setEditor(saved); setRevision((v) => v + 1); notify('Статтю збережено') }}
    onDeleted={() => { setEditor(null); setRevision((v) => v + 1); notify('Статтю видалено') }} /></div>
  return <div className="blog-admin">
    <PageHeader title="Блог сайту" help="website" description="Статті й новини для сайту Vaporka: чернетки, відкладена публікація, SEO."
      actions={<div className="actions">{siteUrl && <a className="btn ghost" href={siteUrl + '/blog'} target="_blank" rel="noopener noreferrer">Відкрити блог</a>}<button className="btn primary" onClick={() => setEditor({})}>Нова стаття</button></div>} />
    <ErrorBar error={error} />
    {blogEnabled !== null && <div className={'blog-switch ' + (blogEnabled ? 'on' : 'off')} role="status"><span><strong>{blogEnabled ? 'Блог показується на сайті' : 'Блог вимкнено'}</strong>{blogEnabled ? ' — розділ є в меню, статті в пошуку й sitemap.' : ' — розділ прихований, адреси /blog віддають 404. Статті тут зберігаються й повернуться після ввімкнення.'}</span><button className={'btn small ' + (blogEnabled ? 'ghost' : 'primary')} disabled={toggling} onClick={toggleBlog}>{blogEnabled ? 'Вимкнути блог' : 'Увімкнути блог'}</button></div>}
    <div className="blog-admin-filters">
      <input className="input" aria-label="Пошук статей" placeholder="Пошук за заголовком…" value={q} onChange={(e) => setQ(e.target.value)} />
      <select className="input" aria-label="Стан статей" value={status} onChange={(e) => { setStatus(e.target.value); setPage(0) }}>
        <option value="">Усі стани</option><option value="draft">Чернетки</option><option value="published">Опубліковані й заплановані</option><option value="archived">Архів</option>
      </select>
    </div>
    {!data ? (!error && <Loading />) : data.items.length === 0 ? <Empty title="Статей поки немає">Створіть першу статтю або змініть фільтри.</Empty> : (
      <div className="blog-admin-posts">{data.items.map((post) => {
        const [label, tone] = postState(post)
        return <article className="card" key={post.id}>
          <div>
            <StateBadge tone={tone}>{label}</StateBadge>{post.rubric && <span className="faint"> · {post.rubric}</span>}
            <h2>{post.title}</h2>
            {post.excerpt && <p>{post.excerpt}</p>}
            <p className="muted">{date(post.published_at)} · {post.author_name}{post.updated_by ? ` · змінив ${post.updated_by}` : ''}</p>
          </div>
          <div className="actions"><button className="btn" disabled={busy} onClick={() => open(post.id)}>Редагувати</button></div>
        </article>
      })}</div>
    )}
    {data?.total > LIMIT && <nav className="blog-admin-pagination" aria-label="Сторінки"><button className="btn" disabled={page === 0} onClick={() => setPage((v) => v - 1)}>← Назад</button><span>{page + 1} / {Math.ceil(data.total / LIMIT)}</span><button className="btn" disabled={(page + 1) * LIMIT >= data.total} onClick={() => setPage((v) => v + 1)}>Далі →</button></nav>}
  </div>
}
