#!/usr/bin/env node
// Automated, human-in-the-loop credential generator and Fly Sprites Connector seeder
// for LinkedIn ($LINKEDIN_TOKEN), GitHub Fine-Grained PAT ($GITHUB_PAT), and
// Ollama Cloud ($OLLAMA_API_KEY).
//
// Security guarantees:
//   - Connects to the user's signed-in Chrome via the local `shoulder` unix socket.
//   - Never bypasses passwords, passkeys, 2FA, or CAPTCHAs; pauses cleanly for the
//     user to confirm/approve in Chrome.
//   - Never prints, logs, or passes any raw token on argv; captures generated tokens
//     in Node memory and pipes them directly over stdin into `sprite_secrets.mjs rotate`.
//   - Always closes every browser tab it opened in a finally block.
//
// Usage:
//   SHOULDER_SOCK=~/Library/Caches/shoulder/<session>/sock \
//   SHOULDER_PREFIX=/<token> \
//     node scripts/sprite_seed_secrets.mjs \
//       [--only linkedin|github|ollama] [--sprite ai-trends-daily] [--org ORG] \
//       [--repo jmcarbo/ai-trends-daily] [--no-gh]
import { spawnSync } from 'node:child_process';
import { randomBytes } from 'node:crypto';
import { chmodSync, existsSync, mkdirSync, readdirSync, readFileSync, realpathSync, writeFileSync } from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseOptions, UsageError } from './lib/cli.mjs';
import { DEFAULT_REPO, DEFAULT_SPRITE } from './sprite_secrets.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const APP_FILE = path.join(ROOT, '.secrets/linkedin-app.json');
const TOKEN_FILE = path.join(ROOT, '.secrets/linkedin-token.json');
const LINKEDIN_APP_ID = process.env.LINKEDIN_APP_ID ?? '265197295';
const REDIRECT_PORT = 8765;
const REDIRECT_URI = `http://localhost:${REDIRECT_PORT}/callback`;

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function expandHome(p) {
  if (!p) return p;
  return p.startsWith('~/') ? path.join(os.homedir(), p.slice(2)) : p;
}

function discoverShoulderSocket() {
  const base = path.join(os.homedir(), 'Library', 'Caches', 'shoulder');
  if (!existsSync(base)) return '';
  const socks = [];
  for (const entry of readdirSync(base, { withFileTypes: true })) {
    if (!entry.isDirectory()) continue;
    const candidate = path.join(base, entry.name, 'sock');
    if (existsSync(candidate)) socks.push(candidate);
  }
  return socks.length === 1 ? socks[0] : '';
}

class ShoulderClient {
  constructor(socketPath, prefix) {
    this.socketPath = socketPath;
    this.prefix = prefix.startsWith('/') ? prefix.replace(/\/+$/, '') : `/${prefix.replace(/\/+$/, '')}`;
    this.openedTabs = new Set();
  }

  request(method, endpoint, body = null) {
    return new Promise((resolve, reject) => {
      const req = http.request(
        {
          socketPath: this.socketPath,
          hostname: 'shoulder',
          path: `${this.prefix}/${endpoint.replace(/^\/+/, '')}`,
          method,
          headers: body !== null ? { 'Content-Length': Buffer.byteLength(body) } : {},
          timeout: 30_000,
        },
        (res) => {
          let data = '';
          res.setEncoding('utf8');
          res.on('data', (chunk) => {
            data += chunk;
          });
          res.on('end', () => {
            if (res.statusCode >= 400) {
              reject(new Error(`shoulder ${method} ${endpoint} failed (${res.statusCode}): ${data.trim().slice(0, 200)}`));
              return;
            }
            resolve(data);
          });
        },
      );
      req.on('error', reject);
      req.on('timeout', () => req.destroy(new Error(`shoulder ${method} ${endpoint} timed out`)));
      if (body !== null) req.write(body);
      req.end();
    });
  }

  async open(url, { background = false } = {}) {
    const out = await this.request('POST', background ? 'open?background=1' : 'open', url);
    const match = /opened\s+(t\d+):/.exec(out);
    if (!match) throw new Error(`Could not parse opened tab ID from shoulder output: ${out.slice(0, 120)}`);
    this.openedTabs.add(match[1]);
    return match[1];
  }

  async focus(tab) {
    await this.request('POST', `focus?tab=${encodeURIComponent(tab)}`);
  }

  async wait(tab, query = 'idle=1&timeout=15') {
    return this.request('GET', `wait?tab=${encodeURIComponent(tab)}&${query}`);
  }

  async js(tab, code) {
    const raw = await this.request('POST', `js?tab=${encodeURIComponent(tab)}`, code);
    try {
      return JSON.parse(raw);
    } catch {
      return raw.trim();
    }
  }

  async close(tab) {
    if (!tab) return;
    try {
      await this.request('POST', `close?tab=${encodeURIComponent(tab)}`);
    } catch {
      // Ignore if already closed.
    } finally {
      this.openedTabs.delete(tab);
    }
  }

  async closeAll() {
    for (const tab of [...this.openedTabs]) {
      await this.close(tab);
    }
  }
}

function runRotateSecret(secretKind, secretValue, extraArgs = []) {
  const args = [
    path.join(ROOT, 'scripts/sprite_secrets.mjs'),
    'rotate',
    '--secret',
    secretKind,
    '--stdin',
    ...extraArgs,
  ];
  const res = spawnSync(process.execPath, args, {
    input: secretValue,
    encoding: 'utf8',
    cwd: ROOT,
  });
  if (res.error) throw new Error(`Failed to invoke sprite_secrets.mjs: ${res.error.message}`);
  if (res.stdout?.trim()) console.log(res.stdout.trim());
  if (res.status !== 0) {
    const errOut = (res.stderr || '').trim();
    throw new Error(`sprite_secrets rotate --secret ${secretKind} failed: ${errOut}`);
  }
}

function ensureSecretsDir() {
  const dir = path.join(ROOT, '.secrets');
  mkdirSync(dir, { recursive: true, mode: 0o700 });
  chmodSync(dir, 0o700);
}

async function ensureLinkedInAppCredentials(client) {
  if (existsSync(APP_FILE)) {
    return JSON.parse(readFileSync(APP_FILE, 'utf8'));
  }
  console.log('[linkedin] Reading LinkedIn app credentials from Developer Portal...');
  const tab = await client.open(`https://www.linkedin.com/developers/apps/${LINKEDIN_APP_ID}/auth`, { background: true });
  try {
    await client.wait(tab, 'selector=%23clientIdInput&timeout=30');
    // Click "Show" button next to primary client secret if hidden, then read values in memory.
    const creds = await client.js(
      tab,
      `(async () => {
        const show = [...document.querySelectorAll('button')].find(b => b.innerText.trim() === 'Show');
        if (show) show.click();
        for (let i = 0; i < 20; i++) {
          const cid = document.querySelector('#clientIdInput')?.value || '';
          const sec = document.querySelector('#primaryClientSecret')?.value || '';
          if (cid && sec && !/^[•*]+$/.test(sec)) return { clientId: cid, clientSecret: sec };
          await new Promise(r => setTimeout(r, 250));
        }
        return {
          clientId: document.querySelector('#clientIdInput')?.value || '',
          clientSecret: document.querySelector('#primaryClientSecret')?.value || '',
        };
      })()`,
    );
    if (!creds?.clientId || !creds?.clientSecret) {
      throw new Error('Could not read LinkedIn clientId/clientSecret from Developer Portal (ensure signed in to LinkedIn)');
    }
    ensureSecretsDir();
    const app = {
      appId: LINKEDIN_APP_ID,
      clientId: creds.clientId,
      clientSecret: creds.clientSecret,
      redirectUri: REDIRECT_URI,
      pageUrn: 'urn:li:organization:145549344',
      scopes: ['openid', 'profile', 'w_member_social', 'email'],
    };
    writeFileSync(APP_FILE, JSON.stringify(app, null, 2), { mode: 0o600 });
    chmodSync(APP_FILE, 0o600);
    console.log('[linkedin] Saved app credentials to .secrets/linkedin-app.json (mode 0600).');
    return app;
  } finally {
    await client.close(tab);
  }
}

function startLoopbackOAuthServer(expectedState) {
  let resolveCallback;
  let rejectCallback;
  const callbackPromise = new Promise((resolve, reject) => {
    resolveCallback = resolve;
    rejectCallback = reject;
  });

  const server = http.createServer((req, res) => {
    const reqUrl = new URL(req.url || '/', `http://127.0.0.1:${REDIRECT_PORT}`);
    if (reqUrl.pathname !== '/callback') {
      res.writeHead(404);
      res.end('Not found');
      return;
    }
    const code = reqUrl.searchParams.get('code');
    const state = reqUrl.searchParams.get('state');
    const error = reqUrl.searchParams.get('error');
    res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
    res.end('<h1>LinkedIn authorization received. You may close this tab.</h1>');
    if (error) {
      rejectCallback(new Error(`LinkedIn OAuth returned error: ${error}`));
    } else if (!code) {
      rejectCallback(new Error('LinkedIn OAuth callback missing code'));
    } else if (state !== expectedState) {
      rejectCallback(new Error('LinkedIn OAuth state mismatch'));
    } else {
      resolveCallback(code);
    }
  });

  return new Promise((resolve, reject) => {
    server.once('error', reject);
    server.listen(REDIRECT_PORT, '127.0.0.1', () => resolve({ server, callbackPromise }));
  });
}

async function seedLinkedIn(client, { sprite, org, repo, noGh }) {
  console.log('\n=== [1/3] LinkedIn Access Token ===');
  const app = await ensureLinkedInAppCredentials(client);
  const state = randomBytes(16).toString('hex');
  const { server, callbackPromise } = await startLoopbackOAuthServer(state);

  const authUrl = new URL('https://www.linkedin.com/oauth/v2/authorization');
  authUrl.searchParams.set('response_type', 'code');
  authUrl.searchParams.set('client_id', app.clientId);
  authUrl.searchParams.set('redirect_uri', app.redirectUri);
  authUrl.searchParams.set('state', state);
  authUrl.searchParams.set('scope', app.scopes.join(' '));

  const tab = await client.open(authUrl.toString());
  let code;
  try {
    console.log('[linkedin] Opened LinkedIn OAuth consent in Chrome — approve if prompted (waiting up to 180s)...');
    const timeout = new Promise((_, reject) =>
      setTimeout(() => reject(new Error('Timed out waiting for LinkedIn OAuth consent')), 180_000),
    );
    code = await Promise.race([callbackPromise, timeout]);
  } finally {
    server.close();
    await client.close(tab);
  }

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
  const tokenData = await tokenRes.json();
  if (!tokenRes.ok || !tokenData?.access_token) {
    throw new Error(`LinkedIn token exchange failed (${tokenRes.status})`);
  }

  const meRes = await fetch('https://api.linkedin.com/v2/userinfo', {
    headers: { Authorization: `Bearer ${tokenData.access_token}` },
    signal: AbortSignal.timeout(20_000),
  });
  const me = await meRes.json();
  if (!meRes.ok || !me?.sub) {
    throw new Error(`LinkedIn /v2/userinfo verification failed (${meRes.status})`);
  }

  const personUrn = `urn:li:person:${me.sub}`;
  const expiresAt = new Date(Date.now() + Number(tokenData.expires_in) * 1000).toISOString();

  ensureSecretsDir();
  writeFileSync(
    TOKEN_FILE,
    JSON.stringify(
      {
        accessToken: tokenData.access_token,
        scope: tokenData.scope,
        obtainedAt: new Date().toISOString(),
        expiresAt,
        personUrn,
        name: me.name,
      },
      null,
      2,
    ),
    { mode: 0o600 },
  );
  chmodSync(TOKEN_FILE, 0o600);
  console.log(`[linkedin] Token verified for ${me.name} (${personUrn}), expires ${expiresAt}.`);

  const rotateArgs = ['--sprite', sprite, '--person-urn', personUrn, '--expires-at', expiresAt];
  if (org) rotateArgs.push('--org', org);
  runRotateSecret('linkedin', tokenData.access_token, rotateArgs);

  if (!noGh) {
    const syncRes = spawnSync(
      process.execPath,
      [path.join(ROOT, 'scripts/linkedin_renew.mjs'), '--sync', '--repo', repo],
      { encoding: 'utf8', cwd: ROOT },
    );
    if (syncRes.status === 0 && syncRes.stdout.trim()) {
      console.log(syncRes.stdout.trim());
    }
  }
}

async function seedOllama(client, { sprite, org }) {
  console.log('\n=== [2/3] Ollama Cloud API Key ===');
  // Ollama's #api-key-name enforces maxlength="20".
  const stamp = new Date().toISOString().slice(2, 10).replace(/-/g, '');
  const keyName = `ai-trends-${stamp}`;
  const tab = await client.open('https://ollama.com/settings/keys');
  try {
    await client.wait(tab, 'idle=1&timeout=15');
    // Wait if sign-in is required.
    const deadline = Date.now() + 120_000;
    let ready = false;
    while (Date.now() < deadline) {
      const check = await client.js(
        tab,
        `({ url: location.href, hasCreate: [...document.querySelectorAll('button')].some(b => /create api key/i.test(b.innerText)) })`,
      );
      if (check?.hasCreate) {
        ready = true;
        break;
      }
      console.log('[ollama] Waiting for Ollama sign-in in Chrome...');
      await sleep(2500);
    }
    if (!ready) throw new Error('Timed out waiting for Ollama keys page');

    // Click Create API key, fill #api-key-name, submit #api-key-form, and read #api-key-result code in memory.
    const createdKey = await client.js(
      tab,
      `(async () => {
        const keyName = ${JSON.stringify(keyName)};
        const openBtn = [...document.querySelectorAll('button')].find(b => /^create api key$/i.test(b.innerText.trim()));
        if (!openBtn) return { error: 'no-create-button' };
        openBtn.click();

        let input = null;
        for (let i = 0; i < 30; i++) {
          input = document.querySelector('#api-key-name');
          if (input && input.offsetParent !== null) break;
          input = null;
          await new Promise(r => setTimeout(r, 200));
        }
        if (!input) return { error: 'no-name-input' };
        input.focus();
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
        setter.call(input, keyName);
        input.dispatchEvent(new Event('input', { bubbles: true }));
        input.dispatchEvent(new Event('change', { bubbles: true }));

        const form = document.querySelector('#api-key-form') || input.closest('form');
        const submit = form?.querySelector('button[type="submit"]');
        if (!submit) return { error: 'no-submit-button' };
        submit.click();

        for (let i = 0; i < 60; i++) {
          await new Promise(r => setTimeout(r, 250));
          const codeEl = document.querySelector('#api-key-result code');
          if (codeEl) {
            const val = (codeEl.textContent || '').trim();
            if (val.length >= 20) return { key: val };
          }
          const errText = (document.querySelector('#api-key-result')?.textContent || '').trim();
          if (errText && !document.querySelector('#api-key-result code') && errText.length > 0 && i > 10) {
            return { error: 'ollama-response: ' + errText.slice(0, 120) };
          }
        }
        return { error: 'key-not-found-in-dom' };
      })()`,
    );

    if (!createdKey?.key) {
      throw new Error(`Could not capture Ollama API key automatically (${createdKey?.error || 'unknown'}). Create it on ollama.com/settings/keys and run: pbpaste | npm run sprite:rotate -- --secret ollama --stdin`);
    }
    console.log(`[ollama] Captured new Ollama Cloud API key '${keyName}' in memory (not printed).`);
    const rotateArgs = ['--sprite', sprite];
    if (org) rotateArgs.push('--org', org);
    runRotateSecret('ollama', createdKey.key, rotateArgs);
  } finally {
    await client.close(tab);
  }
}

async function seedGithub(client, { sprite, org, repo }) {
  console.log('\n=== [3/3] GitHub Fine-Grained PAT ===');
  const keyName = `ai-trends-daily-sprite-${new Date().toISOString().slice(0, 10).replace(/-/g, '')}`;
  const repoShort = repo.includes('/') ? repo.split('/')[1] : repo;
  const tab = await client.open('https://github.com/settings/personal-access-tokens/new');
  try {
    await client.focus(tab);
    const sudoDeadline = Date.now() + 180_000;
    let onForm = false;
    let promptedSudo = false;
    while (Date.now() < sudoDeadline) {
      const state = await client.js(
        tab,
        `({
          url: location.href,
          title: document.title,
          hasNameInput: !!document.querySelector('input[name*="name"], #user_programmatic_access_name'),
        })`,
      );
      if (state?.hasNameInput) {
        onForm = true;
        break;
      }
      if (!promptedSudo) {
        console.log('[github] ACTION REQUIRED: complete GitHub "Confirm access" (passkey/2FA) in Chrome...');
        promptedSudo = true;
      }
      await sleep(1500);
    }
    if (!onForm) throw new Error('Timed out waiting for GitHub fine-grained PAT creation form');

    // Best-effort pre-fill: token name, 90d expiration, Only select repositories -> target repo, Contents: Read and write.
    const prefill = await client.js(
      tab,
      `(async () => {
        const keyName = ${JSON.stringify(keyName)};
        const repoShort = ${JSON.stringify(repoShort)};
        const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set;
        const nameInput = document.querySelector('#user_programmatic_access_name, input[name*="name"]');
        if (nameInput) {
          setter.call(nameInput, keyName);
          nameInput.dispatchEvent(new Event('input', { bubbles: true }));
          nameInput.dispatchEvent(new Event('change', { bubbles: true }));
        }

        // Select "Only select repositories" radio
        const onlyRepos = [...document.querySelectorAll('input[type="radio"]')].find(r => {
          const lbl = r.closest('label')?.innerText || document.querySelector('label[for="' + r.id + '"]')?.innerText || '';
          return /only select repositories/i.test(lbl);
        });
        if (onlyRepos && !onlyRepos.checked) {
          onlyRepos.click();
          await new Promise(r => setTimeout(r, 400));
        }

        // Try opening repository picker and selecting target repo
        const repoPicker = [...document.querySelectorAll('button, summary')].find(el => /select repositories/i.test(el.innerText || ''));
        if (repoPicker) {
          repoPicker.click();
          await new Promise(r => setTimeout(r, 500));
          const filter = document.querySelector('input[placeholder*="Search"], input[aria-label*="Search"], input[type="search"]');
          if (filter) {
            setter.call(filter, repoShort);
            filter.dispatchEvent(new Event('input', { bubbles: true }));
            await new Promise(r => setTimeout(r, 600));
          }
          const repoBtn = [...document.querySelectorAll('button, li, label, [role="menuitemcheckbox"], [role="option"]')]
            .find(el => el.offsetParent && new RegExp('\\\\b' + repoShort.replace(/[.*+?^$()|[\\]\\\\]/g, '\\\\$&') + '\\\\b').test(el.innerText || ''));
          if (repoBtn) repoBtn.click();
        }
        return { filledName: !!nameInput, selectedOnlyRepos: !!onlyRepos };
      })()`,
    );

    console.log(`[github] Pre-filled token name '${keyName}' (${JSON.stringify(prefill)}).`);
    console.log(`[github] ACTION REQUIRED in Chrome: verify Repository='${repo}' and Repository permissions -> Contents='Read and write', then click 'Generate token'. Waiting up to 180s...`);

    const genDeadline = Date.now() + 180_000;
    let pat = '';
    while (Date.now() < genDeadline) {
      const found = await client.js(
        tab,
        `(() => {
          for (const el of document.querySelectorAll('input, code, pre, span, clipboard-copy')) {
            const vals = [el.value, el.getAttribute?.('value'), el.textContent].filter(Boolean);
            for (const v of vals) {
              const m = String(v).match(/github_pat_[A-Za-z0-9_]{40,}/);
              if (m) return m[0];
            }
          }
          return '';
        })()`,
      );
      if (typeof found === 'string' && found.startsWith('github_pat_')) {
        pat = found;
        break;
      }
      await sleep(1500);
    }
    if (!pat) throw new Error('Timed out waiting for generated GitHub PAT');

    console.log('[github] Captured new fine-grained PAT in memory (not printed).');
    const rotateArgs = ['--sprite', sprite, '--repo', repo];
    if (org) rotateArgs.push('--org', org);
    runRotateSecret('github', pat, rotateArgs);
  } finally {
    await client.close(tab);
  }
}

async function main() {
  const options = parseOptions(process.argv, 2, {
    flags: ['no-gh'],
    values: ['only', 'sprite', 'org', 'repo', 'shoulder-sock', 'shoulder-prefix'],
  });
  const only = options.only || 'all';
  if (!['all', 'linkedin', 'github', 'ollama'].includes(only)) {
    throw new UsageError('--only must be one of: all, linkedin, github, ollama');
  }
  const sprite = options.sprite || DEFAULT_SPRITE;
  const org = options.org || null;
  const repo = options.repo || DEFAULT_REPO;
  const noGh = Boolean(options['no-gh']);

  const sock = expandHome(options['shoulder-sock'] || process.env.SHOULDER_SOCK || discoverShoulderSocket());
  const prefix = options['shoulder-prefix'] || process.env.SHOULDER_PREFIX || '';
  if (!sock || !existsSync(sock)) {
    throw new UsageError('Could not locate shoulder unix socket; pass --shoulder-sock /path/to/sock (or set SHOULDER_SOCK)');
  }
  if (!prefix) {
    throw new UsageError('Pass --shoulder-prefix /<session-token> (or set SHOULDER_PREFIX)');
  }

  const client = new ShoulderClient(sock, prefix);
  try {
    if (only === 'all' || only === 'linkedin') {
      await seedLinkedIn(client, { sprite, org, repo, noGh });
    }
    if (only === 'all' || only === 'ollama') {
      await seedOllama(client, { sprite, org });
    }
    if (only === 'all' || only === 'github') {
      await seedGithub(client, { sprite, org, repo });
    }
  } finally {
    await client.closeAll();
  }
  console.log('\nDONE: secret seeding complete.');
}

function invokedDirectly() {
  if (!process.argv[1]) return false;
  try {
    return import.meta.url === pathToFileURL(realpathSync(process.argv[1])).href;
  } catch {
    return false;
  }
}

if (invokedDirectly()) {
  main().catch((error) => {
    console.error('ERROR', error.message);
    process.exit(error instanceof UsageError ? 2 : 1);
  });
}
