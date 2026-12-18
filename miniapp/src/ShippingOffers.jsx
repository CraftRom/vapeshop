import './ShippingOffers.css'

function ShippingCard({ offer }) {
  const { title, ends_on, earned, qty, min_qty, min_amount, missing_qty, missing_amount, categories } = offer
  const conditions = [`від ${min_qty} шт.`, min_amount > 0 && `від ${min_amount} грн до знижок`].filter(Boolean)
  const left = [missing_qty > 0 && `${missing_qty} шт.`, Number(missing_amount) > 0 && `${Number(missing_amount).toLocaleString('uk-UA')} грн`].filter(Boolean)
  const fraction = Math.min(1, qty / min_qty, min_amount ? Number(offer.amount) / min_amount : 1)
  return <div className={'shipping-reward' + (earned ? ' earned' : '')}>
    <div className="reward-meta"><span>{title}</span><time dateTime={ends_on}>до {ends_on.split('-').reverse().join('.')}</time></div>
    <strong>{earned ? '✓ Доставка за рахунок магазину' : 'Безкоштовна доставка'}</strong>
    <div>{categories.length ? categories.join(', ') : 'Усі товари'} · {conditions.join(' і ')}</div>
    {!earned && <>
      <progress value={fraction} max="1" aria-label="Виконання умов акції" />
      <b>Додайте ще {left.join(' і ')}</b>
    </>}
    {earned && <div>Комісія за післяплату окремо</div>}
  </div>
}

export default function ShippingOffers({ offers }) {
  if (!offers?.length) return null
  return <div className="shipping-rewards" role="status" aria-live="polite">
    <ShippingCard offer={offers[0]} />
    {offers.length > 1 && <details><summary>Інші акції на доставку ({offers.length - 1})</summary>
      {offers.slice(1).map(offer => <ShippingCard key={offer.id} offer={offer} />)}
    </details>}
  </div>
}
