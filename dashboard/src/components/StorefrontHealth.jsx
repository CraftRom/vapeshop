import {useCallback,useEffect,useRef,useState} from 'react'
import {api} from '../api'
import {ErrorBar,Loading,dateTime} from './ui'
import {useVisiblePolling} from './useVisiblePolling'

// «Здоров'я вітрини» (backend shop/services/storefront_health.py): чи сайт і
// Mini App справді продають. Ті самі перевірки планувальник шле в канал
// сповіщень при зміні стану; тут — поточний стан для того, хто відкрив панель.
const LABEL={ok:'У нормі',warn:'Увага',fail:'Проблема'}
const CHIP={ok:'ok',warn:'warn',fail:'bad'}
const isReport=data=>Boolean(data)&&Array.isArray(data.checks)&&typeof data.status==='string'

export default function StorefrontHealth() {
  const [data,setData]=useState(null),[error,setError]=useState(''),[busy,setBusy]=useState(false)
  const alive=useRef(true),running=useRef(false)
  useEffect(()=>{alive.current=true;return()=>{alive.current=false}},[])
  const load=useCallback(async()=>{
    if(running.current)return
    running.current=true;setBusy(true)
    try{
      const next=await api.storefront.health()
      if(!isReport(next))throw new Error('Сервер повернув неповний звіт')
      if(alive.current){setData(next);setError('')}
    }
    catch(error){if(alive.current)setError(error.message)}
    finally{running.current=false;if(alive.current)setBusy(false)}
  },[])
  useVisiblePolling(load,5*60*1000,{immediate:true})
  const problems=data?data.checks.filter(c=>c.status!=='ok'):[]
  return <section className="card storefront-health" aria-label="Здоров'я вітрини">
    <header className="commerce-section-head"><div><h3>Здоров'я вітрини {data && <span className={'chip '+CHIP[data.status]}>{LABEL[data.status]}</span>}</h3><p className="faint">Каталог, помилки JS, замовлення, відвідувачі й оформлення на сайті та в Mini App.</p></div><button className="btn ghost small" disabled={busy} onClick={load}>{busy?'Перевіряємо…':'Перевірити'}</button></header>
    <ErrorBar error={error}/>
    {!data?busy?<Loading rows={2}/>:null:<>
      {problems.length===0&&<p className="commerce-empty">Усе в нормі.</p>}
      <ul className="storefront-health-list">{data.checks.map(check=><li key={check.key} className={'health-'+check.status}>
        <span className={'chip '+CHIP[check.status]}>{LABEL[check.status]}</span>
        <div><strong>{check.title}</strong> <span className="faint">{check.value}</span>{check.hint&&<p>{check.hint}</p>}</div>
      </li>)}</ul>
      <small className="faint">Перевірено {dateTime(data.generated_at)}. Сповіщення про зміни йдуть у канал помилок.</small>
    </>}
  </section>
}
