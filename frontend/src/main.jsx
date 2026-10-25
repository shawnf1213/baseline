import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.jsx'
import AuthGate from './components/AuthGate.jsx'
import { captureSource } from './utils/attribution'

// Before anything rewrites the URL (AuthGate strips its own params), so the
// first visit's tags are read as they arrived.
captureSource()

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <AuthGate>
      <App />
    </AuthGate>
  </StrictMode>,
)
