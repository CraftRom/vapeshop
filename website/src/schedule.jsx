// Графік відправок замовлень (Налаштування → Сайт). Ті самі дані й текст,
// що в Mini App (miniapp/src/schedule.jsx): сервер віддає проміжки й час,
// а речення складаються тут, щоб на обох вітринах читалось однаково.

const ORDINALS = ['перша', 'друга', 'третя', 'четверта']

export function shippingSlots(slots = []) {
  if (slots.length === 1) return [`відправка — ${slots[0]}`]
  return slots.map((slot, i) => `${ORDINALS[i] || `${i + 1}-а`} відправка — ${slot}`)
}

/** «Усі замовлення, підтверджені до 18:00 у будні дні (16:00 у вихідні), відправляються в день замовлення». */
export function cutoffText(shipping) {
  const weekdays = shipping?.cutoff_weekdays, weekend = shipping?.cutoff_weekend
  if (!weekdays && !weekend) return ''
  const when = weekdays && weekend ? `до ${weekdays} у будні дні (${weekend} у вихідні)`
    : weekdays ? `до ${weekdays} у будні дні` : `до ${weekend} у вихідні`
  return `Усі замовлення, підтверджені ${when}, відправляються в день замовлення.`
}

export function ShippingSchedule({ shipping, headingLevel = 2, className = '' }) {
  if (!shipping) return null
  const H = `h${headingLevel}`
  const groups = [['Будні дні', shipping.weekdays], ['Вихідні', shipping.weekend]].filter(([, slots]) => slots?.length)
  const note = cutoffText(shipping)
  return (
    <section className={`shipping-schedule ${className}`.trim()} aria-label="Відправки замовлень">
      <H className="shipping-schedule-title">Відправки замовлень</H>
      {groups.map(([label, slots]) => (
        <div key={label} className="shipping-day">
          <p className="shipping-day-title"><span aria-hidden="true">📦 </span>{label}:</p>
          <ul>{shippingSlots(slots).map((line) => <li key={line}>{line}</li>)}</ul>
        </div>
      ))}
      {note && <p className="shipping-cutoff">{note}</p>}
    </section>
  )
}
