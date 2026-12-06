import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { execSync } from 'node:child_process'
import { readFileSync } from 'node:fs'

function resolveAppVersion() {
  const envVer = (process.env.VITE_APP_VERSION || '').trim()
  if (envVer) {
    return envVer.startsWith('v') ? envVer : `v${envVer}`
  }
  try {
    const tag = execSync('git describe --tags --abbrev=0 --match "v*"', {
      stdio: ['ignore', 'pipe', 'ignore'],
    })
      .toString()
      .trim()
    if (tag) {
      return tag.startsWith('v') ? tag : `v${tag}`
    }
  } catch {
    // Fallback to package.json when .git is unavailable (e.g. Docker builds)
  }
  try {
    const pkg = JSON.parse(readFileSync(new URL('./package.json', import.meta.url), 'utf8'))
    const v = (pkg.version || '1.0.0').trim()
    return v.startsWith('v') ? v : `v${v}`
  } catch {
    return 'v1.0.0'
  }
}

export default defineConfig({
  plugins: [react()],
  define: {
    __APP_VERSION__: JSON.stringify(resolveAppVersion()),
  },
  server: {
    port: 3000,
    host: true,
    proxy: {
      '/api': {
        target: process.env.VITE_BACKEND_URL || 'http://localhost:8085',
        changeOrigin: true,
      }
    }
  },
  test: {
    environment: 'jsdom',
    setupFiles: ['./src/test/setup.js'],
    globals: true,
  },
})
