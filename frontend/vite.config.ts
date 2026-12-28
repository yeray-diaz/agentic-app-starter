import { tanstackStart } from '@tanstack/react-start/plugin/vite'
import { defineConfig } from 'vite'
import type { Plugin } from 'vite'
import viteReact from '@vitejs/plugin-react'
import tailwindcss from '@tailwindcss/vite'
import { nitro } from 'nitro/vite'

/** Dev-only same-origin proxy to the FastAPI backend (no CORS needed in the browser). */
function apiProxy(target: string): Plugin {
  return {
    name: 'starter-api-proxy',
    configureServer(server) {
      server.middlewares.use(async (req, res, next) => {
        if (!req.url?.startsWith('/api/')) return next()
        const headers: Record<string, string> = {}
        for (const [key, value] of Object.entries(req.headers)) {
          if (typeof value === 'string' && !['connection', 'content-length'].includes(key)) {
            headers[key] = value
          }
        }
        // Keep the browser-facing origin so OAuth callback/redirect URLs point back at the frontend.
        if (typeof req.headers.host === 'string') {
          headers['x-forwarded-host'] = req.headers.host
          headers['x-forwarded-proto'] = 'http'
        }
        let body: string | undefined
        if (req.method !== 'GET' && req.method !== 'HEAD') {
          body = await new Promise((resolve) => {
            let data = ''
            req.on('data', (chunk) => (data += chunk))
            req.on('end', () => resolve(data))
          })
        }
        try {
          // redirect: 'manual' — OAuth start/callback redirects must reach the browser, not be followed here.
          const upstream = await fetch(target + req.url, { method: req.method, headers, body, redirect: 'manual' })
          res.statusCode = upstream.status
          upstream.headers.forEach((value, key) => {
            if (!['transfer-encoding', 'connection'].includes(key)) res.setHeader(key, value)
          })
          if (upstream.body) {
            for await (const chunk of upstream.body) res.write(Buffer.from(chunk))
          }
          res.end()
        } catch {
          // never crash the dev server when the backend is down
          res.statusCode = 502
          res.setHeader('content-type', 'application/json')
          res.end(JSON.stringify({ detail: 'Backend unreachable — start it with: cd backend && .venv/bin/python -m uvicorn app.main:app --port 8000' }))
        }
      })
    },
  }
}

export default defineConfig({
  server: { port: 5173 },
  resolve: { tsconfigPaths: true },
  plugins: [
    apiProxy(process.env.STARTER_API ?? 'http://127.0.0.1:8000'),
    tailwindcss(),
    tanstackStart({ srcDirectory: 'src' }),
    viteReact(),
    // Pre-render public pages with Nitro's prerenderer so they are served from disk with ETag/304.
    // `/login` stays dynamic: it depends on ?mode=register and ?oauth_error=<code>.
    nitro({
      prerender: {
        routes: ['/', '/privacy', '/terms'],
        crawlLinks: false,
        failOnError: true,
      },
    }),
  ],
})
