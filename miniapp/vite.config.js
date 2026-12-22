import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import { createHash } from 'node:crypto'
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, relative } from 'node:path'

// A13: content digest of the shipped sources, so a deployed bundle is
// unambiguous even when nobody bumped the version label. Exposed to the app
// as __APP_RELEASE__ and served as /release.json for post-deploy checks.
function sourceFiles(root, dir, out = []) {
  for (const name of readdirSync(join(root, dir))) {
    const path = join(dir, name)
    if (statSync(join(root, path)).isDirectory()) sourceFiles(root, path, out)
    else out.push(path)
  }
  return out
}
function releaseDigest(root) {
  const hash = createHash('sha256')
  const files = [...sourceFiles(root, 'src'), 'index.html', 'package-lock.json', 'vite.config.js']
  for (const file of files.map((f) => f.split('\\').join('/')).sort()) {
    hash.update(file + '\0'); hash.update(readFileSync(join(root, file))); hash.update('\0')
  }
  return hash.digest('hex')
}
function releasePlugin(component) {
  const root = new URL('.', import.meta.url).pathname
  const digest = releaseDigest(root)
  const release = { component, digest, id: `${component}+${digest.slice(0, 12)}` }
  return {
    name: 'release-id',
    config: () => ({ define: { __APP_RELEASE__: JSON.stringify(release.id) } }),
    generateBundle() {
      this.emitFile({ type: 'asset', fileName: 'release.json', source: JSON.stringify({ ...release, built_at: new Date().toISOString() }) + '\n' })
    },
  }
}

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
  plugins: [react(), releasePlugin('miniapp'), debugConsolePlugin()],
  // Застосунок віддається за адресою /app, тож шляхи до ассетів мають
  // будуватися від неї, інакше Telegram запитає їх від кореня і отримає 404.
  base: '/app/',
  build: { outDir: 'dist', sourcemap: false },
})
