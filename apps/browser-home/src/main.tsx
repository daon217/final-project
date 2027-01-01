import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import App from './App.tsx'

async function start() {
  // 개발에서만: ?browser 를 붙이면 가짜 브라우저 창구로 탭 버튼을 확인한다
  if (import.meta.env.DEV && new URLSearchParams(location.search).has('browser')) {
    const { installMockBrowserBridge } = await import('./lib/browserMock')
    installMockBrowserBridge()
  }
  createRoot(document.getElementById('root')!).render(
    <StrictMode>
      <App />
    </StrictMode>,
  )
}

void start()
