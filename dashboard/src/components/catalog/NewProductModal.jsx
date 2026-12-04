import { useMemo, useState } from 'react'
import { api } from '../../api'
import { ErrorBar, Field, Modal, useToast } from '../ui'
import { DescriptionField, DisplayFields, PriceFields, ProductImageField, ReadinessList, SeoFields, SnippetPreview, TaxonomyFields, changeField, emptyProduct, groupPayload, pricePayload, validateProduct } from './ProductFields'

/** Канали обраної групи: категорія чи субкатегорія може бути прихована на сайті або в Mini App. */
export function groupChannels(form, categories, subcategories) {
  const sub = subcategories.find((s) => s.id === Number(form.subcategory_id))
  const cat = categories.find((c) => c.id === Number(form.category_id || sub?.category_id))
  const groups = [cat, sub].filter(Boolean)
  return {
    name: sub?.name || cat?.name || '',
    site: groups.every((g) => g.show_on_site !== false && g.is_active !== false),
    miniapp: groups.every((g) => g.show_in_miniapp !== false && g.is_active !== false),
  }
}

export default function NewProductModal({ categories, subcategories, onClose, onSaved }) {
  const [form, setForm] = useState({ ...emptyProduct })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const notify = useToast()
  const channels = useMemo(() => groupChannels(form, categories, subcategories), [form, categories, subcategories])
  const save = async (event) => {
    event.preventDefault()
    if (busy) return
    const problem = validateProduct(form)
    if (problem) { setError(problem); return }
    setBusy(true); setError('')
    try {
      const product = await api.products.create({ ...form, name: form.name.trim(), ...groupPayload(form), ...pricePayload(form), stock: Number(form.stock), sort_order: Number(form.sort_order), description: form.description || null, photo_url: form.photo_url || null })
      notify(product.site_issues?.length ? `Товар створено · ${product.sku}. Для сайту ще бракує даних` : `Товар створено · ${product.sku}`)
      onSaved(product); onClose()
    } catch (err) { setError(err.message) }
    finally { setBusy(false) }
  }
  return <Modal title="Новий товар" className="product-editor-modal" onClose={() => !busy && onClose()} footer={<><button className="btn ghost" disabled={busy} onClick={onClose}>Скасувати</button><button className="btn" type="submit" form="new-product-form" disabled={busy}>{busy ? 'Створюємо…' : 'Створити товар'}</button></>}>
    <form id="new-product-form" className="catalog-new-form product-editor" onSubmit={save}>
      <div className="product-editor-main">
        <ErrorBar error={error} />
        <fieldset disabled={busy}>
          <section className="catalog-form-section">
            <h3><span className="step" aria-hidden="true">1</span>Основне</h3>
            <Field label="Назва товару" hint="Як шукає покупець: бренд, лінійка, смак, обʼєм"><input className="input" aria-label="Назва товару" required maxLength={255} autoFocus value={form.name} onChange={changeField(setForm, 'name')} placeholder="Напр. Chaser Black Lime 30 мл 50 мг" /></Field>
            <TaxonomyFields form={form} setForm={setForm} categories={categories} subcategories={subcategories} />
          </section>
          <section className="catalog-form-section">
            <h3><span className="step" aria-hidden="true">2</span>Ціна та залишок</h3>
            <PriceFields form={form} setForm={setForm} />
            <DisplayFields form={form} setForm={setForm} />
          </section>
          <section className="catalog-form-section">
            <h3><span className="step" aria-hidden="true">3</span>Фото й опис</h3>
            <ProductImageField form={form} setForm={setForm} />
            <DescriptionField form={form} setForm={setForm} />
          </section>
          <details className="catalog-form-section seo-section">
            <summary><span className="step" aria-hidden="true">4</span>SEO для сайту <small>необовʼязково — порожні поля складуться автоматично</small></summary>
            <SeoFields form={form} setForm={setForm} groupName={channels.name} />
          </details>
        </fieldset>
      </div>
      <aside className="product-editor-side" aria-label="Перевірка картки">
        <ReadinessList form={form} />
        <div className="channel-list">
          <strong>Де буде видно</strong>
          <span className={channels.miniapp ? 'ok' : 'off'}>Бот і Mini App — {channels.miniapp ? 'так' : 'група прихована'}</span>
          <span className={channels.site ? 'ok' : 'off'}>Сайт — {channels.site ? 'так, коли картка готова' : 'група прихована на сайті'}</span>
        </div>
        <SnippetPreview form={form} groupName={channels.name} />
        <div className="catalog-sku-note"><strong>Артикул (SKU) · автоматично</strong><span>Зʼявиться після створення й більше не змінюється.</span></div>
      </aside>
    </form>
  </Modal>
}
