import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import LabOpsApp from './LabOpsApp.jsx'

createRoot(document.getElementById('root')).render(
  <StrictMode>
    <LabOpsApp />
  </StrictMode>,
)
