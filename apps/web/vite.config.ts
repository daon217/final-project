import { readFileSync } from 'node:fs'
import react from '@vitejs/plugin-react'
import { defineConfig, loadEnv, type Plugin } from 'vite'

// 약관 문서(legal/*.md)의 HTML 주석(<!-- 초안 메모, 확인 필요 -->)은 빌드 파일에 넣지 않는다
function stripLegalComments(): Plugin {
  return {
    name: 'coolpick-strip-legal-comments',
    enforce: 'pre',
    load(id) {
      const [file, query] = id.split('?')
      if (query !== 'raw' || !/[\\/]legal[\\/][^\\/]+\.md$/.test(file)) return null
      const text = readFileSync(file, 'utf-8').replace(/<!--[\s\S]*?-->\s*/g, '')
      return `export default ${JSON.stringify(text)}`
    },
  }
}

// API 주소는 https:// 주소이거나, 웹과 같은 서버의 경로(/api 등)만 허용한다
const validApiBase = (v: string) => v.startsWith('https://') || /^\/(?!\/)/.test(v)

// https://vite.dev/config/
export default defineConfig(({ command, mode }) => {
  const env = loadEnv(mode, process.cwd(), 'VITE_')
  const base = env.VITE_API_BASE_URL ?? ''
  if (command === 'build') {
    // 가짜 API는 개발 모드에서만 쓰이지만, 켜 둔 채 빌드하는 실수는 막는다
    if (env.VITE_USE_MOCK === 'true') throw new Error('Turn VITE_USE_MOCK off before building.')
    if (base && !validApiBase(base)) throw new Error('VITE_API_BASE_URL must start with https:// or / (for example /api).')
    // 배포 빌드(npm run build:deploy)는 주소가 반드시 있어야 한다. CI 검사용 빌드(npm run build)는 주소 없이도 통과
    if (mode === 'deploy' && !base) throw new Error('Set VITE_API_BASE_URL (https://… or /api) for a deploy build.')
  }
  return { plugins: [stripLegalComments(), react()] }
})
