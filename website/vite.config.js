import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { createHash } from 'node:crypto'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join } from 'node:path'

// Дайджест вихідних файлів (як у ACCORD): збірка однозначна навіть без
// підняття версії. Доступний у застосунку як __VAPORA_SITE_RELEASE__ і
// віддається як /release.json для перевірки після деплою.
function sourceFiles(root, dir, out = []) {
  for (const name of readdirSync(join(root, dir))) {
    const path = join(dir, name)
    if (statSync(join(root, path)).isDirectory()) sourceFiles(root, path, out)
    else out.push(path)
  }
  return out
}
function releasePlugin(component) {
  const root = new URL('.', import.meta.url).pathname
  const hash = createHash('sha256')
  const files = [...sourceFiles(root, 'src'), 'index.html', 'package-lock.json', 'vite.config.js']
  for (const file of files.map((f) => f.split('\\').join('/')).sort()) {
    hash.update(file + '\0'); hash.update(readFileSync(join(root, file))); hash.update('\0')
  }
  const digest = hash.digest('hex')
  const release = { component, digest, id: `${component}+${digest.slice(0, 12)}` }
  return {
    name: 'vapora-release',
    config: () => ({ define: { __VAPORA_SITE_RELEASE__: JSON.stringify(release.id) } }),
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: 'release.json', source: JSON.stringify({ ...release, built_at: new Date().toISOString() }) + '\n' })
    },
  }
}

// Сайт живе в корені власного домену (SITE_DOMAIN), тож base = '/'.
// Тести (JSDOM) виконують один файл через eval, тож для них — окрема збірка без поділу
// на шматки в dist-test. Продакшн (dist) вантажить кошик, кабінет і markdown окремо.
const single = process.env.VAPORA_SINGLE_BUNDLE === '1'

// Консоль Eruda (src/debugConsole.js) — окремим файлом поза /assets: її не
// вантажить ніхто, крім тестувальника, і вона не входить у бюджет бандла.
function debugConsolePlugin() {
  return {
    name: 'debug-console',
    generateBundle() {
      const file = new URL('./node_modules/eruda/eruda.js', import.meta.url)
      const source = readFileSync(file, 'utf8').replace(/\n\/\/# sourceMappingURL=.*\s*$/, '\n')
      this.emitFile({ type: 'asset', fileName: 'debug/eruda.js', source })
    },
  }
}

export default defineConfig({
  plugins: [react(), releasePlugin('website'), debugConsolePlugin()],
  base: '/',
  build: single
    ? {
        outDir: 'dist-test',
        sourcemap: false,
        modulePreload: false,
        rolldownOptions: {
          output: { format: 'iife' },
          // JSDOM виконує один класичний скрипт через eval. Для помічника
          // Vite адреси визначає документ, резолвера ES-модулів тут немає.
          transform: { define: { 'import.meta.resolve': 'undefined', 'import.meta.url': 'document.baseURI' } },
        },
      }
    : { outDir: 'dist', sourcemap: false },
  server: { proxy: { '/api': { target: 'http://127.0.0.1:8000', changeOrigin: true }, '/media': { target: 'http://127.0.0.1:8000', changeOrigin: true } } },
})
