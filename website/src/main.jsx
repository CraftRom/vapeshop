import { Component, StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.jsx'
import { registerErrorReporting, reportError } from './errors.js'
import './styles.css'
import { track } from './funnel.js'
import { loadConfig } from './core.js'
import { startDebugConsole } from './debugConsole.js'

registerErrorReporting()

/** Помилка рендеру не лишає покупця з білим екраном: повідомлення з оновленням, а подробиці — в журнал. */
class CrashScreen extends Component {
  state = { failed: false }
  static getDerivedStateFromError() { return { failed: true } }
  componentDidCatch(error, info) {
    const frame = (info?.componentStack || '').trim().split('\n')[0]?.trim().slice(0, 200) || ''
    reportError('site.render.error', { message: error?.message || String(error), name: error?.name, component: frame })
  }
  render() {
    if (!this.state.failed) return this.props.children
    return (
      <main className="wrap crash" role="alert">
        <h1>Щось пішло не так</h1>
        <p className="muted">Ми вже отримали повідомлення про помилку. Оновіть сторінку — кошик збережено.</p>
        <button type="button" className="btn primary" onClick={() => location.reload()}>Оновити сторінку</button>
      </main>
    )
  }
}

createRoot(document.getElementById('root')).render(<StrictMode><CrashScreen><App /></CrashScreen></StrictMode>)
track('visit')
// Консоль Eruda для тестування на телефоні: лише якщо увімкнено в панелі й відкрито з ?eruda=1.
loadConfig().then((config) => startDebugConsole(config?.debug_console)).catch(() => {})
