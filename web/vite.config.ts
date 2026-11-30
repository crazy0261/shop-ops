import { defineConfig, type Plugin } from 'vite'

/** 让 `/login` 在开发与预览服务器上等价于 `/login.html`。 */
function loginAlias(): Plugin {
  const rewrite = (url: string | undefined): string | undefined =>
    url === '/login' || url?.startsWith('/login?') ? '/login.html' : url

  return {
    name: 'login-alias',
    configureServer(server) {
      server.middlewares.use((req, _res, next) => {
        req.url = rewrite(req.url)
        next()
      })
    },
    configurePreviewServer(server) {
      server.middlewares.use((req, _res, next) => {
        req.url = rewrite(req.url)
        next()
      })
    },
  }
}

export default defineConfig({
  plugins: [loginAlias()],
  server: {
    host: '127.0.0.1',
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: false,
      },
    },
  },
  build: {
    rollupOptions: {
      input: {
        main: 'index.html',
        login: 'login.html',
        collect1688: 'collect-1688.html',
        products: 'products.html',
        productEdit: 'product-edit.html',
        pricing: 'pricing.html',
        queue: 'queue.html',
        listing: 'listing.html',
        collectIns: 'collect-ins.html',
        collectTiktok: 'collect-tiktok.html',
        studio: 'studio.html',
        publish: 'publish.html',
        tasks: 'tasks.html',
        finance: 'finance.html',
        report: 'report.html',
        stores: 'stores.html',
        storeAccounts: 'store-accounts.html',
        plugins: 'plugins.html',
        system: 'system.html',
        models: 'models.html',
      },
    },
  },
})
