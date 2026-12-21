import { useEffect, useState } from 'react'
import { api } from '../api'
import { ErrorBar, Loading } from '../components/ui'
import { PageHeader } from '../components/page'
import './reviews.css'

// Воронка продажів сайту й Mini App: анонімні кроки без cookies (website/src/funnel.js,
// miniapp/src/funnel.js). Один візит — одна вкладка за день; повтори кроку не рахуються.
// Браузери з «Не відстежувати» не враховано.
const PERIODS = [[7, '7 днів'], [30, '30 днів'], [90, '90 днів']]
const CHANNELS = [['site', 'Сайт'], ['miniapp', 'Mini App']]
const pct = (v) => v == null ? '—' : `${v.toLocaleString('uk-UA')}%`

export default function Funnel() {
  const [days, setDays] = useState(30)
  const [channel, setChannel] = useState('site')
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  useEffect(() => {
    let alive = true
    setError(''); setData(null)
    api.storefront.funnel(days, channel).then((r) => { if (alive) setData(r) }).catch((e) => { if (alive) setError(e.message) })
    return () => { alive = false }
  }, [days, channel])
  const top = data ? Math.max(1, data.steps[0].visits) : 1
  // Найбільша втрата між сусідніми кроками — підказка, куди дивитися першим.
  const worst = data?.steps.slice(1).filter((s) => s.of_previous != null).sort((a, b) => a.of_previous - b.of_previous)[0]
  const channelName = CHANNELS.find(([v]) => v === channel)[1]
  return (
    <div className="funnel-page">
      <PageHeader title="Воронка продажів" description="Скільки покупців доходять від входу до замовлення, де відпадають і на яких полях оформлення помиляються. Без cookies і персональних даних." />
      <div className="funnel-filters">
        <div className="segmented" role="group" aria-label="Канал">
          {CHANNELS.map(([value, label]) => <button key={value} type="button" aria-pressed={channel === value} onClick={() => setChannel(value)}>{label}</button>)}
        </div>
        <div className="segmented" role="group" aria-label="Період">
          {PERIODS.map(([value, label]) => <button key={value} type="button" aria-pressed={days === value} onClick={() => setDays(value)}>{label}</button>)}
        </div>
      </div>
      <ErrorBar error={error} />
      {!data && !error && <Loading />}
      {data && <>
        <section className="card" aria-label={`Кроки: ${channelName}`}>
          <ol className="funnel-steps">
            {data.steps.map((s) => (
              <li key={s.step} className="funnel-step">
                <span>{s.step === 'visit' ? (channel === 'site' ? 'Відвідали сайт' : 'Відкрили Mini App') : s.label}</span>
                <span className="funnel-bar" aria-hidden="true"><span style={{ width: `${Math.round(s.visits * 100 / top)}%` }} /></span>
                <span className="funnel-numbers"><strong>{s.visits.toLocaleString('uk-UA')}</strong> · {pct(s.of_first)}
                  {s.of_previous != null && <span className="funnel-drop"><br />від попереднього {pct(s.of_previous)}</span>}</span>
              </li>
            ))}
          </ol>
          {worst && worst.of_previous < 100 && <p className="faint u-mb-0">Найбільше втрачаємо на кроці «{worst.label}»: доходить {pct(worst.of_previous)} від попереднього.</p>}
          <p className="faint u-mb-0">Замовлень із каналу «{channelName}» за цей період у базі: {data.orders}. Кількість у воронці може бути меншою — частина браузерів просить не відстежувати.</p>
        </section>
        <div className="funnel-grid">
          <section className="card">
            <h2 className="u-mt-0">Помилки на оформленні</h2>
            <p className="faint">Скільки візитів, що почали оформлення, хоч раз отримали помилку поля. Вміст полів не зберігається.</p>
            {data.field_errors.length === 0 ? <p className="faint u-mb-0">Помилок ще немає.</p> : (
              <table className="funnel-table"><thead><tr><th>Поле</th><th>Візити</th><th>Від оформлень</th></tr></thead>
                <tbody>{data.field_errors.map((f) => <tr key={f.field}><td>{f.label}</td><td>{f.visits}</td><td>{pct(f.of_checkout)}</td></tr>)}</tbody></table>
            )}
          </section>
          <section className="card">
            <h2 className="u-mt-0">Звідки приходять</h2>
            {data.sources.length === 0 ? <p className="faint">Даних ще немає.</p> : (
              <table className="funnel-table"><thead><tr><th>Джерело</th><th>Візити</th></tr></thead>
                <tbody>{data.sources.map((s) => <tr key={s.source}><td>{s.source === 'direct' ? 'Напряму / закладки' : s.source}</td><td>{s.visits}</td></tr>)}</tbody></table>
            )}
          </section>
        </div>
        <section className="card">
          <h2 className="u-mt-0">Спосіб оплати: що доходить до продажу</h2>
          <p className="faint">Обидва канали. «Доведено» — оплачено, відправлено або виконано; частка рахується серед уже закритих замовлень (доведені + скасовані).</p>
          {data.payments.length === 0 ? <p className="faint u-mb-0">Замовлень за період ще немає.</p> : (
            <table className="funnel-table"><thead><tr><th>Канал</th><th>Оплата</th><th>Замовлень</th><th>Доведено</th><th>Скасовано</th><th>У роботі</th><th>Доведено з закритих</th></tr></thead>
              <tbody>{data.payments.map((p) => <tr key={p.channel + p.payment_method}><td>{CHANNELS.find(([v]) => v === p.channel)?.[1] || p.channel}</td><td>{p.label}</td><td>{p.orders}</td><td>{p.completed}</td><td>{p.cancelled}</td><td>{p.in_progress}</td><td>{pct(p.completion)}</td></tr>)}</tbody></table>
          )}
        </section>
        <section className="card">
          <h2 className="u-mt-0">По днях</h2>
          {data.days.length === 0 ? <p className="faint">Даних ще немає.</p> : (
            <table className="funnel-table"><thead><tr><th>День</th><th>Візити</th><th>Кошик</th><th>Оформлення</th><th>Замовлення</th></tr></thead>
              <tbody>{[...data.days].reverse().slice(0, 31).map((d) => <tr key={d.day}><td>{new Date(d.day).toLocaleDateString('uk-UA', { day: 'numeric', month: 'short' })}</td><td>{d.visit}</td><td>{d.add_to_cart}</td><td>{d.begin_checkout}</td><td>{d.purchase}</td></tr>)}</tbody></table>
          )}
        </section>
      </>}
    </div>
  )
}
