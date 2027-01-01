import { readFileSync } from 'node:fs'
import react from '@vitejs/plugin-react'
import { defineConfig, type Plugin } from 'vite'

// 약관 문서(legal/*.md)의 HTML 주석(<!-- 초안 메모, 확인 필요 -->)은 빌드 파일에 넣지 않는다
function stripLegalComments(): Plugin {
  return {
    name: 'coolpick-strip-legal-comments',
    enforce: 'pre',
    load(id) {
      const [file, query] = id.split('?')
      if (query !== 'raw' || !/[\\/]legal[\\/][^\\/]+\.md$/.test(file)) return null
      const text = readFileSync(file, 'utf-8').replace(/^[ \t]*<!--[\s\S]*?-->[ \t]*\r?\n?/gm, '').replace(/[ \t]*<!--[\s\S]*?-->/g, '')
      return `export default ${JSON.stringify(text)}`
    },
  }
}

// API 주소는 https:// 주소이거나, 웹과 같은 서버의 경로(/api 등)만 허용한다
const validApiBase = (v: string) => /^(https:\/\/[\w-]+(\.[\w-]+)+(:\d+)?)?(\/(?!\/)[\w./-]*)?$/.test(v)

const validResultPath = (v: string) => /^\/(?!\/)[\w./-]*$/.test(v)

// 빌드 파일에 실제로 들어가는 값(config)을 검사한다
const checkBuild: Plugin = {
  name: 'coolpick-check-build',
  apply: 'build',
  configResolved({ env, mode, isProduction }) {
    const base = env.VITE_API_BASE_URL ?? ''
    // 가짜 API는 개발 모드에서만 쓰인다. NODE_ENV가 production이 아니면 빌드 파일에도 들어가므로 막는다
    if (!isProduction) throw new Error('Build with NODE_ENV=production. Other values put the fake API in the build.')
    if (env.VITE_USE_MOCK === 'true') throw new Error('Turn VITE_USE_MOCK off before building.')
    if (!validApiBase(base)) throw new Error('VITE_API_BASE_URL must be an https:// address or a path such as /api.')
    // 배포 빌드(npm run build:deploy)는 주소가 반드시 있어야 한다. CI 검사용 빌드(npm run build)는 주소 없이도 통과
    if (mode === 'deploy' && !base) throw new Error('Set VITE_API_BASE_URL (https://… or /api) for a deploy build.')
    // 결과 페이지 경로: 같은 사이트 안의 경로("/…")만. 배포 빌드에는 꼭 있어야 한다
    const resultPath = env.VITE_RESULT_PATH ?? ''
    if (resultPath && !validResultPath(resultPath)) throw new Error('VITE_RESULT_PATH must be a path on the same site, such as /.')
    if (mode === 'deploy' && !resultPath) throw new Error('Set VITE_RESULT_PATH (for example /) for a deploy build.')
  },
}

// https://vite.dev/config/
export default defineConfig(({ command }) => ({
  // 빌드는 상대 경로: 브라우저 앱이 https://coolpickapp.com/home/ 같은 어느 경로로 띄워도 파일을 찾는다
  // 개발은 /home/ 아래에서 띄워 실제와 같은 경로 구조로 확인한다(http://localhost:5174/home/)
  base: command === 'build' ? './' : '/home/',
  plugins: [stripLegalComments(), react(), checkBuild],
  // 웹(apps/web, 5173)과 같이 띄울 수 있게 포트를 나눈다
  server: { port: 5174 },
  preview: { port: 4174 },
}))
