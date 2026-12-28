import { Field } from '../ui'
import ImageField from '../ImageField'
import RichTextEditor from '../RichTextEditor'
import { SITE_ISSUES, SITE_RULES, siteIssues } from '../../commerce'

export const emptyProduct = { name: '', category_id: '', subcategory_id: '', description: '', photo_url: '', price: '', old_price: '', stock: 0, sort_order: 0, is_active: true, is_new: false, is_sale: false, seo_title: '', seo_description: '', image_alt: '' }
export const changeField = (setForm, key) => (event) => setForm((form) => ({ ...form, [key]: event.target.type === 'checkbox' ? event.target.checked : event.target.value }))
export function groupPayload(form) { return { category_id: form.category_id ? Number(form.category_id) : null, subcategory_id: form.subcategory_id ? Number(form.subcategory_id) : null } }
export function pricePayload(form) { return { price: Number(form.price), old_price: form.old_price === '' || form.old_price == null ? null : Number(form.old_price), is_sale: Boolean(form.is_sale) } }
export function validateProduct(form) {
  if (!form.name?.trim()) return 'Вкажіть назву товару'
  if (form.price === '' || !Number.isFinite(Number(form.price)) || Number(form.price) < 0) return 'Вкажіть невід’ємну ціну'
  if (form.is_sale && (!form.old_price || Number(form.old_price) <= Number(form.price))) return 'Для акції стара ціна має бути більшою за поточну'
  if (!Number.isInteger(Number(form.stock)) || Number(form.stock) < 0) return 'Залишок має бути цілим невід’ємним числом'
  return ''
}
export function TaxonomyFields({ form, setForm, categories, subcategories }) {
  const available = subcategories.filter((s) => !form.category_id || !s.category_id || Number(s.category_id) === Number(form.category_id))
  const changeCategory = (event) => {
    const category_id = event.target.value
    const current = subcategories.find((s) => s.id === Number(form.subcategory_id))
    setForm((old) => ({ ...old, category_id, subcategory_id: category_id && current?.category_id && current.category_id !== Number(category_id) ? '' : old.subcategory_id }))
  }
  return <div className="grid k2">
    <Field label="Категорія" hint="Можна залишити порожньою"><select className="input" aria-label="Категорія товару" value={form.category_id ?? ''} onChange={changeCategory}><option value="">Без категорії</option>{categories.map((c) => <option key={c.id} value={c.id}>{c.name}{!c.is_active ? ' · прихована' : ''}</option>)}</select></Field>
    <Field label="Субкатегорія" hint="Може існувати без категорії"><select className="input" aria-label="Субкатегорія товару" value={form.subcategory_id ?? ''} onChange={changeField(setForm, 'subcategory_id')}><option value="">Без субкатегорії</option>{available.map((s) => <option key={s.id} value={s.id}>{s.name}{s.category_name ? ` · ${s.category_name}` : ''}{!s.is_active ? ' · прихована' : ''}</option>)}</select></Field>
  </div>
}
export function PriceFields({ form, setForm }) {
  return <div className="stack">
    <div className="grid k2">
      <Field label="Ціна, ₴"><input className="input" aria-label="Ціна товару" type="number" min="0" step="0.01" required value={form.price ?? ''} onChange={changeField(setForm, 'price')} /></Field>
      <Field label="Стара ціна, ₴" hint="Відображається лише для акції"><input className="input" aria-label="Стара ціна товару" type="number" min="0" step="0.01" value={form.old_price ?? ''} onChange={changeField(setForm, 'old_price')} /></Field>
    </div>
    <label className="catalog-check"><input type="checkbox" checked={Boolean(form.is_sale)} onChange={changeField(setForm, 'is_sale')} />Акція — показувати знижку на вітрині та в боті</label>
  </div>
}
export function DisplayFields({ form, setForm }) {
  return <div className="stack">
    <div className="grid k2"><Field label="Залишок, шт"><input className="input" aria-label="Залишок товару" type="number" min="0" step="1" value={form.stock} onChange={changeField(setForm, 'stock')} /></Field><Field label="Порядок у каталозі"><input className="input" aria-label="Порядок товару" type="number" step="1" value={form.sort_order} onChange={changeField(setForm, 'sort_order')} /></Field></div>
    <label className="catalog-check"><input type="checkbox" checked={Boolean(form.is_active)} onChange={changeField(setForm, 'is_active')} />Активний — показувати в боті, Mini App і на сайті</label>
    <label className="catalog-check"><input type="checkbox" checked={Boolean(form.is_new)} onChange={changeField(setForm, 'is_new')} />Новинка — позначка й розділ «Новинки»</label>
  </div>
}
export function DescriptionField({ form, setForm }) {
  const length = String(form.description || '').trim().length
  const short = length < SITE_RULES.descriptionMin
  return <div className={'catalog-description' + (short ? ' is-short' : '')}><RichTextEditor label="Опис товару" previewTitle={form.name} value={form.description || ''} onChange={(value) => setForm((old) => ({ ...old, description: value }))} rows={10} maxLength={20000} placeholder="Смак, обʼєм, міцність, сумісність, комплектація — те, що шукає покупець" hint={short ? `${length} / мін. ${SITE_RULES.descriptionMin} символів — коротший опис не публікується на сайті` : `${length} символів · достатньо для сайту`} /></div>
}

function Counter({ value, ideal, max }) {
  const n = String(value || '').length
  return <span className={'seo-counter' + (n > ideal ? ' over' : '')}>{n} / {ideal}{max > ideal ? ` (макс. ${max})` : ''}</span>
}

const money = (value) => `${new Intl.NumberFormat('uk-UA').format(Number(value || 0))} грн`
const TITLE_LIMIT = 70, DESCRIPTION_LIMIT = 160
/** Орієнтовно те, що складе сервер, коли поле порожнє (shop/services/seo.py: product_title,
 *  product_description): цілі фрази без «…» і відповідно до наявності. */
export function autoSeo(form) {
  const name = String(form.name || '').trim() || 'Назва товару'
  const inStock = Number(form.stock) > 0
  const variants = inStock ? [`${name} — купити за ${money(form.price)}`, `${name} — ціна ${money(form.price)}`, name] : [`${name} — немає в наявності`, name]
  const options = variants.flatMap((v) => [`${v} | Vaporka`, v])
  const title = options.find((v) => v.length <= TITLE_LIMIT) || name
  // Підзаголовки (зокрема жирний рядок «**Смак**») сервер пропускає, решту розмітки прибирає.
  const text = String(form.description || '').replace(/^\s*(#{1,6}\s.*|\*\*[^*]+\*\*:?\s*)$/gm, ' ').replace(/\[([^\]]*)\]\([^)]*\)/g, '$1').replace(/[#*_>`|]/g, ' ').replace(/\s+/g, ' ').trim()
  let description = inStock ? `${name}: ціна ${money(form.price)}, є в наявності.` : `${name}: зараз немає в наявності.`
  for (const sentence of text.split(/(?<=[.!?])\s+/).filter(Boolean)) {
    if (description.length + 1 + sentence.length > DESCRIPTION_LIMIT) break
    description += ' ' + sentence
  }
  return { title, description }
}

/** Прев'ю сніпета в пошуку: так картку побачать у Google. */
export function SnippetPreview({ form, siteUrl = '' }) {
  const auto = autoSeo(form)
  const title = form.seo_title || auto.title
  const host = siteUrl.replace(/^https?:\/\//, '').replace(/\/$/, '') || 'сайт Vaporka'
  return <div className="seo-snippet" aria-label="Прев'ю в пошуку">
    <span className="seo-snippet-url">{host} › product</span>
    <strong className="seo-snippet-title">{title}</strong>
    <span className="seo-snippet-text">{form.seo_description || auto.description}</span>
  </div>
}

export function SeoFields({ form, setForm }) {
  const auto = autoSeo(form)
  return <div className="stack">
    <Field label={<>SEO-заголовок <Counter value={form.seo_title} ideal={60} max={120} /></>} hint="Порожньо — складеться автоматично з назви, ціни й наявності. «Купити» зникне саме, коли товару немає"><input className="input" aria-label="SEO-заголовок" maxLength={120} value={form.seo_title || ''} onChange={changeField(setForm, 'seo_title')} placeholder={auto.title} /></Field>
    <Field label={<>SEO-опис <Counter value={form.seo_description} ideal={160} max={300} /></>} hint="Порожньо — перші речення опису. Пошуковик показує до ~160 символів"><textarea className="input seo-description-input" aria-label="SEO-опис" maxLength={300} value={form.seo_description || ''} onChange={changeField(setForm, 'seo_description')} placeholder={auto.description} /></Field>
    <Field label="Підпис фото (alt)" hint="Для пошуку зображень і екранних читалок. Порожньо — назва товару"><input className="input" aria-label="Підпис фото" maxLength={200} value={form.image_alt || ''} onChange={changeField(setForm, 'image_alt')} placeholder={form.name || 'Назва товару'} /></Field>
  </div>
}

/** Живий чекліст: що потрібно, щоб картка потрапила на сайт. */
export function ReadinessList({ form }) {
  const issues = siteIssues(form)
  const rows = Object.entries(SITE_ISSUES).map(([key, text]) => ({ key, ok: !issues.includes(key), text: { name: 'Назва', price: 'Ціна', photo: 'Фото', description: `Опис від ${SITE_RULES.descriptionMin} символів`, category: 'Категорія або субкатегорія' }[key], problem: text }))
  return <div className={'readiness ' + (issues.length ? 'warn' : 'ok')} role="status">
    <strong>{issues.length ? `Для сайту бракує: ${issues.length}` : 'Готово для сайту'}</strong>
    <ul>{rows.map((row) => <li key={row.key} className={row.ok ? 'ok' : 'miss'}><span aria-hidden="true">{row.ok ? '✓' : '•'}</span>{row.ok ? row.text : row.problem}</li>)}</ul>
    {issues.length > 0 && <small>Без цього товар працює в боті й Mini App, але не показується на сайті.</small>}
  </div>
}
export function ProductImageField({ form, setForm }) {
  return <ImageField folder="products" label="Зображення товару" value={form.photo_url || ''} onChange={(photo_url) => setForm((old) => ({ ...old, photo_url }))} hint="Завантажте файл, виберіть зі сховища або вкажіть посилання. Великі фото стискаються автоматично." />
}
