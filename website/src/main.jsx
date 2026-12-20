import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import App from './App.jsx'
import './styles.css'
import { track } from './funnel.js'

createRoot(document.getElementById('root')).render(<StrictMode><App /></StrictMode>)
track('visit')
