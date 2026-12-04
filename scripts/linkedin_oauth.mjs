// Runs LinkedIn 3-legged OAuth against the attached Chrome and stores the token.
// On a clean checkout it also reads the app credentials and registers the
// loopback redirect URI, so this single command is enough after app creation.
// Usage: node scripts/linkedin_oauth.mjs
import { chromium } from 'playwright-core';
import { chmodSync, existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import { randomBytes } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const resolvePath = (value) => (path.isAbsolute(value) ? value : path.join(ROOT, value));
const APP_FILE = resolvePath(process.env.LINKEDIN_APP_FILE ?? '.secrets/linkedin-app.json');
const TOKEN_FILE = resolvePath(process.env.LINKEDIN_TOKEN_FILE ?? '.secrets/linkedin-token.json');
const APP_ID = process.env.LINKEDIN_APP_ID ?? '265197295';
const REDIRECT_URI = process.env.LINKEDIN_REDIRECT_URI ?? 'http://localhost:8765/callback';

for (const dir of new Set([path.dirname(APP_FILE), path.dirname(TOKEN_FILE)])) {
  const created = !existsSync(dir);
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  if (created || dir === path.join(ROOT, '.secrets')) chmodSync(dir, 0o700);
}

const browser = await chromium.connectOverCDP(process.env.CDP_URL ?? 'http://127.0.0.1:9222');
const page = await browser.contexts()[0].newPage();
page.setDefaultTimeout(45_000);

async function ensureAppCredentials() {
  if (existsSync(APP_FILE)) return JSON.parse(readFileSync(APP_FILE, 'utf8'));

  await page.goto(`https://www.linkedin.com/developers/apps/${APP_ID}/auth`, { waitUntil: 'domcontentloaded' });
  const block = page.locator('form').filter({ hasText: 'Authorized redirect URLs' }).first();
  await block.waitFor({ timeout: 30_000 });

  if (!(await block.innerText()).includes(REDIRECT_URI)) {
    await block.locator('button').first().click();
    const add = block.getByRole('button', { name: 'Add redirect URL' });
    if (await add.count()) await add.click();
    const input = block.locator('input[placeholder*="http"]').last();
    await input.fill(REDIRECT_URI);
    await block.getByRole('button', { name: 'Update' }).click();
    await page.waitForTimeout(2500);
  }

  const show = page.getByRole('button', { name: 'Show' }).first();
  if (await show.count()) await show.click();
  const app = {
    appId: APP_ID,
    clientId: await page.locator('#clientIdInput').inputValue(),
    clientSecret: await page.locator('#primaryClientSecret').inputValue(),
    redirectUri: REDIRECT_URI,
    pageUrn: 'urn:li:organization:145549344',
    scopes: ['openid', 'profile', 'w_member_social', 'email'],
  };
  writeFileSync(APP_FILE, JSON.stringify(app, null, 2), { mode: 0o600 });
  chmodSync(APP_FILE, 0o600);
  console.log('SAVED', APP_FILE);
  return app;
}

const app = await ensureAppCredentials();
const state = randomBytes(16).toString('hex');

const authUrl = new URL('https://www.linkedin.com/oauth/v2/authorization');
authUrl.searchParams.set('response_type', 'code');
authUrl.searchParams.set('client_id', app.clientId);
authUrl.searchParams.set('redirect_uri', app.redirectUri);
authUrl.searchParams.set('state', state);
authUrl.searchParams.set('scope', app.scopes.join(' '));

let code = null;
let returnedState = null;
let callbackUrl = null;

// The loopback callback has no server. Intercept it so the code is not lost
// in Chrome's network-error page.
await page.route(`${app.redirectUri}**`, async (route) => {
  callbackUrl = route.request().url();
  await route.fulfill({ status: 200, contentType: 'text/html', body: '<h1>LinkedIn authorization received.</h1>' });
});

try {
  await page.goto(authUrl.toString(), { waitUntil: 'domcontentloaded' });
} catch {
  // The loopback callback has no server; the code is still in the URL.
}

const deadline = Date.now() + 120_000;
console.log('ACTION REQUIRED: approve the LinkedIn consent in the Chrome window.');
while (Date.now() < deadline) {
  const url = callbackUrl ?? page.url();
  if (url.startsWith(app.redirectUri)) {
    const u = new URL(url);
    code = u.searchParams.get('code');
    returnedState = u.searchParams.get('state');
    break;
  }
  await page.waitForTimeout(1000);
}

if (!code) {
  const safeUrl = new URL(page.url());
  safeUrl.search = safeUrl.search ? '?<redacted>' : '';
  console.log('NO CODE. Current page:', safeUrl.toString());
  console.log((await page.evaluate(() => document.body.innerText)).split('\n').filter(Boolean).slice(0, 30).join('\n'));
  console.log('Complete the consent in Chrome, then re-run this script.');
  await browser.close();
  process.exit(1);
}
if (returnedState !== state) throw new Error('OAuth state mismatch');

const tokenRes = await fetch('https://www.linkedin.com/oauth/v2/accessToken', {
  method: 'POST',
  signal: AbortSignal.timeout(20_000),
  headers: { 'Content-Type': 'application/x-www-form-urlencoded' },
  body: new URLSearchParams({
    grant_type: 'authorization_code',
    code,
    client_id: app.clientId,
    client_secret: app.clientSecret,
    redirect_uri: app.redirectUri,
  }),
});
const token = await tokenRes.json();
if (!tokenRes.ok || !token.access_token) {
  console.error('TOKEN ERROR', tokenRes.status, token);
  process.exit(1);
}

const meRes = await fetch('https://api.linkedin.com/v2/userinfo', {
  headers: { Authorization: `Bearer ${token.access_token}` },
  signal: AbortSignal.timeout(20_000),
});
const me = await meRes.json();
if (!meRes.ok) {
  console.error('USERINFO ERROR', meRes.status, me);
  process.exit(1);
}

writeFileSync(TOKEN_FILE, JSON.stringify({
  accessToken: token.access_token,
  scope: token.scope,
  obtainedAt: new Date().toISOString(),
  expiresAt: new Date(Date.now() + token.expires_in * 1000).toISOString(),
  personUrn: `urn:li:person:${me.sub}`,
  name: me.name,
}, null, 2), { mode: 0o600 });
chmodSync(TOKEN_FILE, 0o600);

console.log('TOKEN OK');
console.log('  person:', me.name, `urn:li:person:${me.sub}`);
console.log('  scopes:', token.scope);
console.log('  expires:', new Date(Date.now() + token.expires_in * 1000).toISOString());
console.log('SAVED', TOKEN_FILE);
await browser.close();
