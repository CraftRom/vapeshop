import { useEffect, useState } from 'react'
import { api } from '../api'
import { ErrorBar, Loading } from '../components/ui'
import { PageHeader } from '../components/page'
import './reviews.css'

// Воронка сайту: анонімні кроки без cookies (website/src/funnel.js). Один візит —
// одна вкладка за день; повтори кроку не рахуються. Браузери з «Не відстежувати» не враховано.
const PERIODS = [[7, '7 днів'], [30, '30 днів'], [90, '90 днів']]
const pct = (v) => v == null ? '—' : `${v.toLocaleString('uk-UA')}%`

export default function Funnel() {
  const [days, setDays] = useState(30)
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let alive = true
    setError('')
    api.storefront.funnel(days).then((r) => { if (alive) setData(r) }).catch((e) => { if (alive) setError(e.message) })
    return () => { alive = false }
  }, [days])
  const top = data ? Math.max(1, data.steps[0].visits) : 1
  // Найбільша втрата між сусідніми кроками — підказка, куди дивитися першим.
  const worst = data?.steps.slice(1).filter((s) => s.of_previous != null).sort((a, b) => a.of_previous - b.of_previous)[0]
  return (
    <div className="funnel-page">
      <PageHeader title="Воронка сайту" description="Скільки відвідувачів доходять від входу на сайт до замовлення і де найбільше відпадають. Без cookies і персональних даних." />
      <div className="segmented" role="group" aria-label="Період">
        {PERIODS.map(([value, label]) => <button key={value} type="button" aria-pressed={days === value} onClick={() => setDays(value)}>{label}</button>)}
      </div>
      <ErrorBar error={error} />
      {!data && !error && <Loading />}
      {data && <>
        <section className="card">
          <ol className="funnel-steps">
            {data.steps.map((s) => (
              <li key={s.step} className="funnel-step">
                <span>{s.label}</span>
                <span className="funnel-bar" aria-hidden="true"><span style={{ width: `${Math.round(s.visits * 100 / top)}%` }} /></span>
                <span className="funnel-numbers"><strong>{s.visits.toLocaleString('uk-UA')}</strong> · {pct(s.of_first)}
                  {s.of_previous != null && <span className="funnel-drop"><br />від попереднього {pct(s.of_previous)}</span>}</span>
              </li>
            ))}
          </ol>
          {worst && worst.of_previous < 100 && <p className="faint u-mb-0">Найбільше втрачаємо на кроці «{worst.label}»: доходить {pct(worst.of_previous)} від попереднього.</p>}
          <p className="faint u-mb-0">Замовлень із сайту за цей період у базі: {data.site_orders}. Кількість у воронці може бути меншою — частина браузерів просить не відстежувати.</p>
        </section>
        <div className="funnel-grid">
          <section className="card">
            <h2 className="u-mt-0">Звідки приходять</h2>
            {data.sources.length === 0 ? <p className="faint">Даних ще немає.</p> : (
              <table className="funnel-table"><thead><tr><th>Джерело</th><th>Візити</th></tr></thead>
                <tbody>{data.sources.map((s) => <tr key={s.source}><td>{s.source === 'direct' ? 'Напряму / закладки' : s.source}</td><td>{s.visits}</td></tr>)}</tbody></table>
            )}
          </section>
          <section className="card">
            <h2 className="u-mt-0">По днях</h2>
            {data.days.length === 0 ? <p className="faint">Даних ще немає.</p> : (
              <table className="funnel-table"><thead><tr><th>День</th><th>Візити</th><th>Кошик</th><th>Замовлення</th></tr></thead>
                <tbody>{[...data.days].reverse().slice(0, 31).map((d) => <tr key={d.day}><td>{new Date(d.day).toLocaleDateString('uk-UA', { day: 'numeric', month: 'short' })}</td><td>{d.visit}</td><td>{d.add_to_cart}</td><td>{d.purchase}</td></tr>)}</tbody></table>
            )}
          </section>
        </div>
      </>}
    </div>
  )
}
