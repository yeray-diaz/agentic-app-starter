/**
 * Starter E2E smoke suite (Playwright).
 * Requires the backend (:8000, started with STARTER_OAUTH_DEV=1 for the dev OAuth check) and the
 * frontend dev server (:5173) running. Exits non-zero on any failure. Run: node e2e/smoke.mjs
 *
 * Optional env:
 *   STARTER_URL=http://localhost:5173
 *   STARTER_API_URL=http://127.0.0.1:8000
 *   E2E_ADMIN_EMAIL=e2e-admin@example.com   # when the backend has STARTER_ADMIN_EMAILS set to it
 *   E2E_REQUIRE_ADMIN=1                     # fail if the admin console is not reachable
 */
import { chromium } from '../frontend/node_modules/playwright/index.mjs'

const BASE = process.env.STARTER_URL || 'http://localhost:5173'
const API = process.env.STARTER_API_URL || 'http://127.0.0.1:8000'
const ADMIN_EMAIL = process.env.E2E_ADMIN_EMAIL || 'e2e-admin@example.com' // scaffold:admin
const REQUIRE_ADMIN = process.env.E2E_REQUIRE_ADMIN === '1' // scaffold:admin
let failed = 0
const check = (name, cond, extra = '') => {
  if (cond) console.log('  ✓', name)
  else {
    failed++
    console.log('  ✗', name, extra)
  }
}
const unique = () => Math.random().toString(36).slice(2, 10)

const browser = await chromium.launch()
const context = await browser.newContext({ viewport: { width: 1440, height: 900 } })
const page = await context.newPage()
const errors = []
page.on('pageerror', (e) => errors.push('pageerror: ' + e.message))
page.on('console', (m) => {
  if (m.type() === 'error' && !m.text().includes('favicon') && !m.text().includes('404') && !m.text().includes('503')) errors.push('console: ' + m.text())
})
page.on('dialog', (dialog) => dialog.accept().catch(() => {}))
const wait = (ms) => page.waitForTimeout(ms)
/** Pages are SSR-rendered on the dev server; wait until hydration has attached event handlers. */
const settle = async (target = page) => {
  await target.waitForLoadState('networkidle').catch(() => {})
  await target.waitForTimeout(400)
}

async function submitAuth({ email, password, name, mode }) {
  await page.goto(BASE + '/login' + (mode === 'register' ? '?mode=register' : ''))
  await page.getByRole('heading', { name: mode === 'register' ? /Create your account/i : /Welcome back/i }).waitFor({ timeout: 8000 })
  await settle()
  if (mode === 'register') {
    await page.locator('input[autocomplete="name"]').fill(name)
  }
  await page.locator('input[type="email"]').fill(email)
  await page.locator('input[type="password"]').fill(password)
  await page.getByRole('button', { name: mode === 'register' ? /Create account →/i : /Sign in →/i }).click()
}

/** Register the account, or sign in if a previous run already created it. */
async function ensureAccount({ email, password, name }) {
  await submitAuth({ email, password, name, mode: 'register' })
  const outcome = await Promise.race([
    page.waitForURL(BASE + '/', { timeout: 10000 }).then(() => 'ok').catch(() => null),
    page.getByRole('alert').waitFor({ timeout: 10000 }).then(() => 'error').catch(() => null),
  ])
  if (outcome === 'error') {
    const text = await page.getByRole('alert').innerText().catch(() => '')
    if (/already exists/i.test(text)) {
      await page.getByRole('button', { name: /^Sign in$/i }).first().click()
      await submitAuth({ email, password, mode: 'login' })
      await page.waitForURL(BASE + '/', { timeout: 10000 })
      return
    }
    throw new Error('auth failed: ' + text)
  }
  await page.getByRole('heading', { name: 'Dashboard' }).waitFor({ timeout: 12000 })
  await settle()
}

try {
  console.log('▸ legal pages + static metadata')
  await page.goto(BASE + '/privacy')
  await page.getByRole('heading', { name: 'Privacy Policy' }).waitFor({ timeout: 8000 })
  const privacyText = await page.locator('body').innerText()
  check(
    'privacy policy is public and complete',
    /Effective/.test(privacyText) && /Delete account/.test(privacyText) && /you@example\.com/.test(privacyText) && /localStorage/.test(privacyText) && /Start fresh/.test(privacyText),
  )
  check('privacy policy covers first-party analytics', /first-party/i.test(privacyText)) // scaffold:analytics
  await page.getByRole('link', { name: 'Terms of Service' }).first().click()
  await page.getByRole('heading', { name: 'Terms of Service' }).waitFor({ timeout: 8000 })
  const termsText = await page.locator('body').innerText()
  check('terms of service is public and linked from privacy', page.url().endsWith('/terms') && /Governing law/.test(termsText) && /AI-generated content/.test(termsText))
  const termsSeo = await page.evaluate(() => ({
    canonical: document.querySelector('link[rel="canonical"]')?.getAttribute('href'),
    description: document.querySelector('meta[name="description"]')?.getAttribute('content') || '',
  }))
  check('legal pages have canonical + route-specific descriptions', termsSeo.canonical === 'https://app.example.com/terms' && termsSeo.description.length > 60, JSON.stringify(termsSeo))

  const robotsTxt = await (await fetch(BASE + '/robots.txt')).text()
  const sitemapXml = await (await fetch(BASE + '/sitemap.xml')).text()
  check(
    'robots.txt + sitemap.xml are published',
    robotsTxt.includes('Sitemap: https://app.example.com/sitemap.xml') && /Disallow: \/admin/.test(robotsTxt) && sitemapXml.includes('<loc>https://app.example.com/</loc>') && sitemapXml.includes('/privacy') && sitemapXml.includes('/terms'),
  )
  const manifest = await (await fetch(BASE + '/manifest.webmanifest')).json()
  check('PWA manifest + service worker are served', manifest.short_name === 'Starter' && (await fetch(BASE + '/sw.js')).ok && (await fetch(BASE + '/icon-512.png')).ok)

  // scaffold:analytics:start
  const ingest = await page.evaluate(async () => {
    const res = await fetch('/api/analytics/events', {
      method: 'POST',
      headers: { 'content-type': 'application/json' },
      body: JSON.stringify({ events: [{ name: 'pageview', path: '/smoke-check?token=secret#frag', visitorId: 'smoke-visitor-1' }, { name: 'not_allowed' }] }),
    })
    return res.json()
  })
  check('first-party analytics ingestion works', ingest.ok === true && ingest.accepted === 1)
  // scaffold:analytics:end

  await page.goto(BASE + '/login')
  await wait(800)
  const loginLegal = await page.locator('body').innerText()
  check(
    'login page links privacy policy + terms',
    /Privacy Policy/.test(loginLegal) && /Terms of Service/.test(loginLegal) && (await page.locator('a[href="/privacy"]').count()) >= 1 && (await page.locator('a[href="/terms"]').count()) >= 1,
  )

  console.log('▸ public landing')
  {
    const landing = await browser.newPage({ viewport: { width: 1440, height: 900 } })
    const landingErrors = []
    landing.on('pageerror', (e) => landingErrors.push(e.message))
    await landing.route('**/api/auth/me', (route) =>
      route.fulfill({ status: 200, contentType: 'application/json', body: JSON.stringify({ authenticated: false, mode: 'local', required: true, user: null }) }),
    )
    await landing.goto(BASE + '/')
    await landing.getByRole('heading', { name: /Ship your next agentic app/i }).waitFor({ timeout: 8000 })
    await settle(landing)
    const landingText = await landing.locator('body').innerText()
    check(
      'anonymous / shows the landing page when auth is required',
      landing.url() === BASE + '/' && /Ship your next agentic app on solid plumbing/.test(landingText) && /Agent on Atlas Agent Engine/.test(landingText) && /Auth, tenancy & admin/.test(landingText),
    )
    const seo = await landing.evaluate(() => ({
      canonical: document.querySelector('link[rel="canonical"]')?.getAttribute('href'),
      h1: document.querySelectorAll('h1').length,
      jsonLd: document.querySelector('script[type="application/ld+json"]')?.textContent || '',
    }))
    check('landing has canonical, JSON-LD and a single H1', seo.canonical === 'https://app.example.com/' && seo.h1 === 1 && /"WebApplication"/.test(seo.jsonLd), JSON.stringify(seo))
    const overflow = await landing.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)
    check('landing has no horizontal overflow', overflow === 0, `overflow=${overflow}`)
    await landing.getByRole('link', { name: /Create your free account/ }).first().click()
    await landing.waitForURL('**/login?mode=register', { timeout: 8000 })
    await wait(600)
    check('landing CTA opens /login?mode=register on the create-account tab', /Create your account\./.test(await landing.locator('body').innerText()))
    check('landing has no uncaught page errors', landingErrors.length === 0, landingErrors.join('; '))
    await landing.close()
  }

  console.log('▸ email account: register → dashboard → items → settings → sign out')
  const email = `e2e-${unique()}@example.com`
  const password = 'e2e-password-123'
  await ensureAccount({ email, password, name: 'E2E User' })
  const itemTitle = `E2E smoke item ${unique()}`
  await page.locator('input[placeholder^="e.g. Review"]').fill(itemTitle)
  await page.getByRole('button', { name: /^Add item$/ }).click()
  await page.getByText(itemTitle).waitFor({ timeout: 8000 })
  await wait(300)
  const statsAfterAdd = await page.getByTestId('item-stats').innerText()
  check('dashboard creates an item and updates stats', /open\s*1/i.test(statsAfterAdd), statsAfterAdd)

  await page.getByRole('button', { name: `Mark ${itemTitle} done` }).click()
  await wait(500)
  const statsAfterDone = await page.getByTestId('item-stats').innerText()
  check('marking an item done updates stats', /done\s*1/i.test(statsAfterDone), statsAfterDone)

  await page.getByRole('button', { name: `Delete ${itemTitle}` }).click()
  await page.getByText(itemTitle).waitFor({ state: 'detached', timeout: 8000 })
  check('deleting an item removes it from the list', true)
  // scaffold:agent:start
  const agentPanel = await page.getByTestId('agent-panel').innerText()
  check('agent panel explains configuration when Agent Engine is not set', /isn’t configured on this server yet|LLM ·/.test(agentPanel), agentPanel.slice(0, 120))
  // scaffold:agent:end

  await page.goto(BASE + '/settings')
  await page.getByRole('heading', { name: 'Settings' }).waitFor({ timeout: 8000 })
  await page.getByTestId('profile-settings').locator('input[placeholder="Optional"]').waitFor({ timeout: 8000 })
  await wait(400)
  await page.getByTestId('profile-settings').locator('input[placeholder="Optional"]').fill('E2E Renamed')
  await page.getByRole('button', { name: /^Save settings$/ }).click()
  await page.getByText('Saved.').waitFor({ timeout: 8000 })
  check('profile settings save and show confirmation', true)
  check('settings shows the account panel', (await page.getByTestId('account-settings').count()) === 1)
  check('settings shows the notifications panel', (await page.getByTestId('push-settings').count()) === 1) // scaffold:push
  check('settings shows the calendar panel', (await page.getByTestId('calendar-settings').count()) === 1) // scaffold:calendar
  check('settings shows the analytics privacy panel', (await page.getByTestId('analytics-settings').count()) === 1) // scaffold:analytics
  // scaffold:push:start
  const settingsText = await page.locator('body').innerText()
  check('settings explains when push reminders are not configured', /push reminders are not configured on this server yet/i.test(settingsText))
  // scaffold:push:end

  await page.goto(BASE + '/')
  await page.getByRole('heading', { name: 'Dashboard' }).waitFor({ timeout: 8000 })
  await page.getByRole('button', { name: /Sign out/i }).click()
  await page.waitForURL(BASE + '/', { timeout: 8000 })
  await wait(600)

  // scaffold:oauth:start
  console.log('▸ OAuth (dev mode simulated provider)')
  {
    const oauthPage = await context.newPage()
    oauthPage.on('dialog', (dialog) => dialog.accept().catch(() => {}))
    await oauthPage.goto(BASE + '/login')
    const google = oauthPage.getByRole('button', { name: /Continue with Google/i })
    await google.waitFor({ timeout: 8000 })
    if (await google.isDisabled()) {
      console.log('  – dev OAuth not enabled on the backend (STARTER_OAUTH_DEV=1) — skipping')
    } else {
      await google.click()
      await oauthPage.getByText('Dev OAuth mode').waitFor({ timeout: 8000 })
      const oauthEmail = `e2e-oauth-${unique()}@example.com`
      await oauthPage.locator('#dev-email').fill(oauthEmail)
      await oauthPage.locator('#dev-name').fill('OAuth User')
      await oauthPage.getByRole('button', { name: /Continue with Google →/i }).click()
      await oauthPage.waitForURL(BASE + '/', { timeout: 12000 })
      await oauthPage.getByRole('heading', { name: 'Dashboard' }).waitFor({ timeout: 12000 })
      await settle(oauthPage)
      const me = await oauthPage.evaluate(async () => (await fetch('/api/auth/me')).json())
      const legacy = await oauthPage.evaluate(() => window.localStorage.getItem('starter:token'))
      check('dev OAuth signs in with an HttpOnly session cookie (no localStorage token)', me.authenticated === true && me.user.email === oauthEmail && me.user.providers.includes('google') && legacy === null)
      await oauthPage.close()
    }
  }

  // scaffold:oauth:end

  // scaffold:admin:start
  console.log('▸ admin console')
  {
    // Fresh context: the shared context is already signed in, and /login would show the signed-in card.
    const adminContext = await browser.newContext({ viewport: { width: 1440, height: 900 } })
    const adminPage = await adminContext.newPage()
    adminPage.on('dialog', (dialog) => dialog.accept().catch(() => {}))
    const adminPassword = 'e2e-admin-password-123'
    await adminPage.goto(BASE + '/login?mode=register')
    await adminPage.getByRole('heading', { name: /Create your account/i }).waitFor({ timeout: 8000 })
    await settle(adminPage)
    await adminPage.locator('input[autocomplete="name"]').fill('E2E Admin')
    await adminPage.locator('input[type="email"]').fill(ADMIN_EMAIL)
    await adminPage.locator('input[type="password"]').fill(adminPassword)
    await adminPage.getByRole('button', { name: /Create account →/i }).click()
    const outcome = await Promise.race([
      adminPage.waitForURL(BASE + '/', { timeout: 10000 }).then(() => 'ok').catch(() => null),
      adminPage.getByRole('alert').waitFor({ timeout: 10000 }).then(() => 'error').catch(() => null),
    ])
    if (outcome === 'error') {
      await adminPage.getByRole('button', { name: /^Sign in$/i }).first().click()
      await adminPage.locator('input[type="email"]').fill(ADMIN_EMAIL)
      await adminPage.locator('input[type="password"]').fill(adminPassword)
      await adminPage.getByRole('button', { name: /Sign in →/i }).click()
      await adminPage.waitForURL(BASE + '/', { timeout: 10000 }).catch(() => {})
    }
    await adminPage.goto(BASE + '/admin')
    const dashboard = adminPage.getByTestId('admin-dashboard')
    const denied = adminPage.getByTestId('admin-denied')
    await Promise.race([dashboard.waitFor({ timeout: 8000 }).catch(() => null), denied.waitFor({ timeout: 8000 }).catch(() => null)])
    if (await dashboard.count()) {
      const text = await adminPage.locator('body').innerText()
      check('admin console loads for the allowlisted owner', /Admin console/.test(text) && /Accounts/.test(text) && (await adminPage.getByTestId('admin-stats').count()) === 1)
    } else if (await denied.count()) {
      check('admin console is owner-only', !REQUIRE_ADMIN || (await adminPage.getByText(/Owner access only/i).count()) === 1, 'backend STARTER_ADMIN_EMAILS is not set to E2E_ADMIN_EMAIL')
      console.log(`  – admin dashboard not reachable (backend STARTER_ADMIN_EMAILS does not include ${ADMIN_EMAIL}) — denied view verified`)
    } else {
      check('admin console renders a state', false, 'neither dashboard nor denied view appeared')
    }
    await adminContext.close()
  }

  // scaffold:admin:end

  check('no uncaught page errors during the main flow', errors.length === 0, errors.join('; '))
} catch (err) {
  failed++
  console.error('  ✗ smoke run crashed:', err)
} finally {
  await browser.close()
}

if (failed) {
  console.error(`\n✗ e2e smoke failed (${failed})`)
  process.exit(1)
}
console.log('\n✓ e2e smoke passed')
