import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import '../styles/global.css'
import '../styles/admin.css'
import '../styles/calibration.css'
import './movil.css'
import { Movil } from './Movil'

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <Movil />
  </StrictMode>,
)
