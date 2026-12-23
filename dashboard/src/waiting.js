// «Чекає 25 хв» — скільки клієнт чекає відповіді магазину. Від 1 год позначка жовта, від 4 год — червона.
export function waitingLabel(since, now = Date.now()) {
  const start = since ? new Date(since).getTime() : NaN
  if (!Number.isFinite(start)) return null
  const minutes = Math.max(0, Math.floor((now - start) / 60000))
  const text = minutes < 1 ? 'щойно' : minutes < 60 ? `${minutes} хв`
    : minutes < 24 * 60 ? `${Math.floor(minutes / 60)} год${minutes % 60 && minutes < 600 ? ` ${minutes % 60} хв` : ''}`
      : `${Math.floor(minutes / 1440)} д`
  return { text: `Чекає ${text}`, level: minutes >= 240 ? 'late' : minutes >= 60 ? 'slow' : 'fresh' }
}
