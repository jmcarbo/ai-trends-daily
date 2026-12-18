#!/usr/bin/env node
// Manage and rotate all secrets for the Fly.io Sprite deployment.
//
// Security guarantees:
//   - Secrets are NEVER accepted via CLI arguments (argv) and NEVER printed.
//   - Third-party API tokens (LinkedIn, GitHub, Gemini) are stored encrypted at
//     rest in Fly.io's organization control plane (Sprites Connectors) and
//     injected at the network edge — NEVER stored on the Sprite VM disk, env,
//     or checkpoints.
//   - Every connector uses a deny-by-default access_policy restricted strictly
//     to Sprites carrying labels `app:ai-trends-daily` and `role:publisher`,
//     verified by re-reading the saved connector after update.
//   - Credentials are tested against the upstream API BEFORE overwriting, and
//     superseded connectors/trigger tokens are removed after the new one is active.
//
// Commands:
//   node scripts/sprite_secrets.mjs status [--sprite NAME] [--org ORG] [--repo owner/name]
//   node scripts/sprite_secrets.mjs rotate --secret linkedin [--from-file PATH | --stdin] [--person-urn URN] [--expires-at ISO] [--sprite NAME] [--org ORG] [--skip-test]
//   node scripts/sprite_secrets.mjs rotate --secret github [--stdin] [--repo owner/name] [--sprite NAME] [--org ORG] [--skip-test]
//   node scripts/sprite_secrets.mjs rotate --secret gemini [--stdin] [--sprite NAME] [--org ORG]
//   node scripts/sprite_secrets.mjs rotate --secret ollama [--stdin] [--sprite NAME] [--org ORG]
//   node scripts/sprite_secrets.mjs rotate --secret trigger [--expiry 2160h] [--allow-unrestricted-v1] [--repo owner/name] [--sprite NAME] [--org ORG]
//   node scripts/sprite_secrets.mjs revoke --secret <linkedin|github|gemini|ollama|trigger> [--sprite NAME] [--org ORG]
//   node scripts/sprite_secrets.mjs sync-config [--sprite NAME] [--org ORG] [--person-urn URN] [--expires-at ISO] [--visibility PUBLIC|CONNECTIONS] [--repo owner/name] [--branch main]
import { spawnSync } from 'node:child_process';
import { existsSync, readFileSync, realpathSync } from 'node:fs';
import path from 'node:path';
import readline from 'node:readline';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseCommand, UsageError } from './lib/cli.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
export const DEFAULT_SPRITE = 'ai-trends-daily';
export const DEFAULT_REPO = 'jmcarbo/ai-trends-daily';
export const SPRITE_REPO_DIR = '/home/sprite/ai-trends-daily';
export const SPRITE_CONFIG_PATH = `${SPRITE_REPO_DIR}/.sprite-config.json`;
export const SPRITE_LABELS = ['app:ai-trends-daily', 'role:publisher'];
const API_VERSION = '2026-12-01';
const GATEWAY_ORIGIN = 'https://api.sprites.dev';
const GATEWAY_URL_RE = /^(https:\/\/api\.sprites\.dev|http:\/\/sprite\.internal)\/v1\/gateway\/[a-z0-9_-]+\/[A-Za-z0-9_-]+$/;

const CONNECTOR_NAMES = {
  linkedin: 'linkedin-api',
  linkedinUpload: 'linkedin-upload-api',
  github: 'github-api',
  gemini: 'gemini',
  ollama: 'ollama',
};

export function redactText(text, secrets = []) {
  let out = String(text ?? '');
  for (const s of secrets) {
    if (typeof s === 'string' && s.length >= 8) {
      out = out.split(s).join('<redacted>');
    }
  }
  return out;
}

export function parseApiJson(raw, context = 'Sprites API') {
  const text = String(raw ?? '').trim();
  const objIdx = text.indexOf('{');
  const arrIdx = text.indexOf('[');
  let start = -1;
  if (objIdx >= 0 && arrIdx >= 0) start = Math.min(objIdx, arrIdx);
  else start = Math.max(objIdx, arrIdx);
  if (start === -1) {
    throw new Error(`${context} returned non-JSON response: ${text.slice(0, 200)}`);
  }
  const candidate = text.slice(start);
  const lastBrace = Math.max(candidate.lastIndexOf('}'), candidate.lastIndexOf(']'));
  const slice = lastBrace >= 0 ? candidate.slice(0, lastBrace + 1) : candidate;
  return JSON.parse(slice);
}

export function flySpritesApi(apiPath, { method = 'GET', body = null, org = null, redactSecrets = [] } = {}) {
  const args = ['sprites', 'api'];
  if (org) args.push('-o', org);
  args.push(
    apiPath,
    '--',
    '-sS',
    '-X',
    method,
    '-H',
    `Sprites-Api-Version: ${API_VERSION}`,
  );
  let input;
  if (body !== null) {
    args.push('-H', 'Content-Type: application/json', '--data-binary', '@-');
    input = JSON.stringify(body);
  }
  const res = spawnSync('fly', args, {
    input,
    encoding: 'utf8',
    env: { ...process.env, FLY_NO_UPDATE_CHECK: '1' },
  });
  if (res.error) throw new Error(`Failed to invoke fly CLI: ${res.error.message}`);
  const combined = redactText(`${res.stdout ?? ''}\n${res.stderr ?? ''}`.trim(), redactSecrets);
  let parsed = null;
  try {
    parsed = parseApiJson(res.stdout || combined, `${method} ${apiPath}`);
  } catch {
    parsed = null;
  }
  if (res.status !== 0) {
    const rawDetail = parsed?.error || parsed?.message || parsed?.result?.message || combined.slice(0, 240);
    const err = new Error(`Sprites API ${method} ${apiPath} failed: ${redactText(rawDetail, redactSecrets)}`);
    err.response = parsed;
    throw err;
  }
  return parsed;
}

export function flySpritesExec(sprite, cmdArgs, { org = null, input = undefined } = {}) {
  const args = ['sprites', 'exec', '-s', sprite];
  if (org) args.push('-o', org);
  args.push('--', ...cmdArgs);
  const res = spawnSync('fly', args, {
    input,
    encoding: 'utf8',
    env: { ...process.env, FLY_NO_UPDATE_CHECK: '1' },
  });
  if (res.error) throw new Error(`Failed to run fly sprites exec: ${res.error.message}`);
  return res;
}

function runGh(args, input = undefined) {
  const res = spawnSync('gh', args, { input, encoding: 'utf8', cwd: ROOT });
  if (res.error) throw new Error(`Could not run gh: ${res.error.message}`);
  if (res.status !== 0) {
    throw new Error(`gh ${args.slice(0, 2).join(' ')} failed: ${(res.stderr || res.stdout).trim()}`);
  }
  return res.stdout.trim();
}

function readAllStdin() {
  return readFileSync(0, 'utf8').trim();
}

function promptHidden(promptText) {
  return new Promise((resolve, reject) => {
    if (!process.stdin.isTTY) {
      reject(new Error('No TTY available; pipe the secret on stdin with --stdin'));
      return;
    }
    const rl = readline.createInterface({ input: process.stdin, output: process.stderr, terminal: true });
    const origWrite = rl._writeToOutput;
    rl._writeToOutput = function writeMasked(str) {
      if (str.startsWith(promptText)) origWrite.call(this, str);
    };
    rl.question(promptText, (answer) => {
      rl.close();
      process.stderr.write('\n');
      resolve(answer.trim());
    });
  });
}

async function readSecretValue({ label, useStdin }) {
  if (useStdin || !process.stdin.isTTY) {
    const val = readAllStdin();
    if (!val) throw new Error(`Empty ${label} received on stdin`);
    return val;
  }
  const val = await promptHidden(`Enter ${label} (hidden): `);
  if (!val) throw new Error(`Empty ${label}`);
  return val;
}

export function buildAccessPolicy(allowedEndpoints = null) {
  return {
    allow_all: false,
    sprite_labels: [...SPRITE_LABELS],
    ...(allowedEndpoints ? { allowed_endpoints: allowedEndpoints } : {}),
  };
}

export function isPolicyCompliant(policy) {
  if (!policy || typeof policy !== 'object') return false;
  if (policy.allow_all !== false) return false;
  const labels = Array.isArray(policy.sprite_labels) ? policy.sprite_labels : [];
  return SPRITE_LABELS.every((req) => labels.includes(req));
}

export function gatewayUrlForConnection(conn) {
  if (!conn?.id || !conn?.provider) return '';
  const url = `${GATEWAY_ORIGIN}/v1/gateway/${conn.provider}/${conn.id}`;
  if (!GATEWAY_URL_RE.test(url)) {
    throw new Error(`Unexpected connector gateway URL format: ${url}`);
  }
  return url;
}

export function findConnectionsForSecret(connections, secretKind) {
  const targetName = CONNECTOR_NAMES[secretKind];
  return (connections ?? []).filter((c) => {
    const candidates = [c.provider_account_name, c.provider_account_id, c.name, c.provider]
      .filter(Boolean)
      .map((s) => String(s).toLowerCase());
    if (secretKind === 'gemini') {
      return candidates.includes('gemini') || candidates.includes('gemini-api');
    }
    if (secretKind === 'ollama') {
      return candidates.includes('ollama') || candidates.includes('ollama-cloud');
    }
    return candidates.includes(targetName);
  });
}

function listConnections(org) {
  const data = flySpritesApi('/v1/oauth/connections', { org });
  return Array.isArray(data?.connections) ? data.connections : [];
}

function readSpriteConfig(sprite, org, { allowMissing = true } = {}) {
  // Use exit code 44 exclusively for "config file does not exist yet" so transport
  // or JSON parse errors NEVER silently return {} and wipe existing metadata.
  const res = flySpritesExec(
    sprite,
    ['sh', '-c', `if [ ! -f "${SPRITE_CONFIG_PATH}" ]; then exit 44; fi; cat "${SPRITE_CONFIG_PATH}"`],
    { org },
  );
  if (res.status === 44) {
    if (allowMissing) return {};
    throw new Error(`Missing ${SPRITE_CONFIG_PATH} on sprite '${sprite}'`);
  }
  if (res.status !== 0) {
    throw new Error(
      `Could not read ${SPRITE_CONFIG_PATH} on sprite '${sprite}' (exit ${res.status}): ${(res.stderr || res.stdout).trim()}`,
    );
  }
  try {
    const parsed = JSON.parse(res.stdout);
    if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed)) {
      throw new Error('config root must be a JSON object');
    }
    return parsed;
  } catch (err) {
    throw new Error(`Malformed JSON in ${SPRITE_CONFIG_PATH} on sprite '${sprite}': ${err.message}`);
  }
}

export function writeSpriteConfig(sprite, patch, { org = null } = {}) {
  const existing = readSpriteConfig(sprite, org, { allowMissing: true });
  const merged = {
    repo: DEFAULT_REPO,
    branch: 'main',
    visibility: 'PUBLIC',
    linkedinConnector: CONNECTOR_NAMES.linkedin,
    linkedinUploadConnector: CONNECTOR_NAMES.linkedinUpload,
    githubConnector: CONNECTOR_NAMES.github,
    geminiConnector: CONNECTOR_NAMES.gemini,
    ollamaConnector: CONNECTOR_NAMES.ollama,
    polishModel: 'deepseek-v4.1-flash:1214',
    pagesWaitAttempts: 40,
    pagesWaitSeconds: 15,
    ...existing,
  };
  for (const [k, v] of Object.entries(patch)) {
    if (v === null) {
      delete merged[k];
    } else if (v !== undefined && v !== '') {
      merged[k] = v;
    }
  }
  const payload = `${JSON.stringify(merged, null, 2)}\n`;
  // Atomic replacement via temp file + mv.
  const res = flySpritesExec(
    sprite,
    [
      'sh',
      '-c',
      `mkdir -p "${SPRITE_REPO_DIR}" && tmp="${SPRITE_CONFIG_PATH}.tmp.$$" && cat > "$tmp" && chmod 644 "$tmp" && mv -f "$tmp" "${SPRITE_CONFIG_PATH}"`,
    ],
    { org, input: payload },
  );
  if (res.status !== 0) {
    throw new Error(`Failed to update ${SPRITE_CONFIG_PATH} on sprite ${sprite}: ${(res.stderr || res.stdout).trim()}`);
  }
  return merged;
}

function testCustomApiConnector(payload, org, secret) {
  const res = flySpritesApi('/v1/oauth/connections/custom_api/test', {
    method: 'POST',
    body: payload,
    org,
    redactSecrets: [secret],
  });
  const status = res?.result?.status ?? (res?.ok ? 'ok' : 'error');
  if (status !== 'ok' && status !== 'success') {
    const msg = redactText(res?.result?.message || res?.error || `status=${status}`, [secret]);
    throw new Error(`Pre-rotation credential test failed: ${msg}`);
  }
  return res;
}

function enforceAndVerifyPolicy(connId, org) {
  if (!connId) throw new Error('Connector API did not return a connection ID');
  const desired = buildAccessPolicy();
  flySpritesApi(`/v1/oauth/connections/${encodeURIComponent(connId)}`, {
    method: 'PUT',
    body: { access_policy: desired },
    org,
  });
  const connections = listConnections(org);
  const saved = connections.find((c) => c.id === connId);
  if (!saved || !isPolicyCompliant(saved.access_policy)) {
    throw new Error(
      `Connector '${connId}' failed access_policy compliance verification (got ${JSON.stringify(saved?.access_policy ?? null)})`,
    );
  }
  return saved;
}

function verifyLinkedInViaSprite(sprite, org, gatewayUrl, connId) {
  if (!GATEWAY_URL_RE.test(gatewayUrl)) {
    throw new Error(`Refusing invalid gateway URL during verification: ${gatewayUrl}`);
  }
  // Prefer native Sprites 2 gateway_base_url (http://sprite.internal/...) when available.
  const res = flySpritesExec(
    sprite,
    [
      'bash',
      '-lc',
      `set -euo pipefail
cd "${SPRITE_REPO_DIR}"
FALLBACK_GW="$1"
CONN_ID="$2"
GW=""
if command -v sprite-env >/dev/null 2>&1 && [ -n "$CONN_ID" ]; then
  GW="$(sprite-env connectors get "$CONN_ID" 2>/dev/null | node -e 'try{const d=JSON.parse(require("fs").readFileSync(0,"utf8")); const u=d.gateway_base_url||d.connector?.gateway_base_url||""; if(u) process.stdout.write(u);}catch{}' || true)"
fi
GW="\${GW:-$FALLBACK_GW}"
URN="$(node -e 'const c=JSON.parse(require("fs").readFileSync(".sprite-config.json","utf8")); process.stdout.write(c.personUrn||"")')"
EXP="$(node -e 'const c=JSON.parse(require("fs").readFileSync(".sprite-config.json","utf8")); process.stdout.write(c.tokenExpiresAt||"")')"
LINKEDIN_API_BASE="$GW" LINKEDIN_PERSON_URN="$URN" LINKEDIN_TOKEN_EXPIRES_AT="$EXP" \
  node scripts/linkedin_renew.mjs --check --min-days 1 --live --require-expiry`,
      '--',
      gatewayUrl,
      connId || '',
    ],
    { org },
  );
  if (res.status !== 0) {
    throw new Error(`Sprite LinkedIn gateway verification failed: ${(res.stderr || res.stdout).trim()}`);
  }
  return res.stdout.trim();
}

function verifyGithubViaSprite(sprite, org, gatewayUrl, repo, connId) {
  if (!GATEWAY_URL_RE.test(gatewayUrl)) {
    throw new Error(`Refusing invalid gateway URL during verification: ${gatewayUrl}`);
  }
  const res = flySpritesExec(
    sprite,
    [
      'bash',
      '-lc',
      `set -euo pipefail
FALLBACK_GW="$1"
REPO="$2"
CONN_ID="$3"
GW=""
if command -v sprite-env >/dev/null 2>&1 && [ -n "$CONN_ID" ]; then
  GW="$(sprite-env connectors get "$CONN_ID" 2>/dev/null | node -e 'try{const d=JSON.parse(require("fs").readFileSync(0,"utf8")); const u=d.gateway_base_url||d.connector?.gateway_base_url||""; if(u) process.stdout.write(u);}catch{}' || true)"
fi
GW="\${GW:-$FALLBACK_GW}"
node -e '
  const [gw, repo] = process.argv.slice(1);
  (async () => {
    const r = await fetch(gw + "/repos/" + repo, {
      headers: { Accept: "application/vnd.github+json", "User-Agent": "ai-trends-daily-sprite/1.0" },
      redirect: "manual",
      signal: AbortSignal.timeout(15000),
    });
    if (r.status !== 200) throw new Error("HTTP " + r.status);
    const data = await r.json();
    if (!data?.permissions?.push) throw new Error("token lacks push (contents:write) permission on " + repo);
    console.log("GITHUB_GATEWAY_OK repo=" + data.full_name + " push=true");
  })().catch(e => { console.error(e.message); process.exit(1); });
' "$GW" "$REPO"`,
      '--',
      gatewayUrl,
      repo,
      connId || '',
    ],
    { org },
  );
  if (res.status !== 0) {
    throw new Error(`Sprite GitHub gateway verification failed: ${(res.stderr || res.stdout).trim()}`);
  }
  return res.stdout.trim();
}

async function rotateLinkedIn(options) {
  const sprite = options.sprite || DEFAULT_SPRITE;
  const org = options.org || null;
  if (options['from-file'] && options.stdin) {
    throw new UsageError('Pass --from-file OR --stdin, not both');
  }

  let accessToken = '';
  let personUrn = options['person-urn'] || '';
  let expiresAt = options['expires-at'] || '';

  if (options['from-file']) {
    const abs = path.isAbsolute(options['from-file'])
      ? options['from-file']
      : path.join(ROOT, options['from-file']);
    if (!existsSync(abs)) throw new Error(`Token file not found: ${abs}`);
    console.log(`Reading LinkedIn token from file: ${abs}`);
    const parsed = JSON.parse(readFileSync(abs, 'utf8'));
    if (!parsed?.accessToken) throw new Error(`Invalid token file ${abs}: missing accessToken`);
    accessToken = parsed.accessToken;
    personUrn = personUrn || parsed.personUrn || '';
    expiresAt = expiresAt || parsed.expiresAt || '';
  } else {
    console.log(`Reading LinkedIn token from ${options.stdin || !process.stdin.isTTY ? 'stdin' : 'interactive hidden prompt'}...`);
    accessToken = await readSecretValue({ label: 'LinkedIn access token', useStdin: Boolean(options.stdin) });
  }

  const existingBefore = findConnectionsForSecret(listConnections(org), 'linkedin');
  const existingUploadBefore = findConnectionsForSecret(listConnections(org), 'linkedinUpload');
  const connectorPayload = {
    name: CONNECTOR_NAMES.linkedin,
    description: 'AI Trends Daily LinkedIn publishing API (rotatable)',
    base_api_url: 'https://api.linkedin.com',
    access_token: accessToken,
    auth_method: 'header',
    auth_header_prefix: 'Bearer',
    auth_custom_header_name: 'Authorization',
    test_url: 'https://api.linkedin.com/v2/userinfo',
    access_policy: buildAccessPolicy(),
  };

  if (!options['skip-test']) {
    console.log('Testing LinkedIn credential via Fly Sprites connector test endpoint...');
    testCustomApiConnector(connectorPayload, org, accessToken);
    console.log('Pre-rotation credential test PASSED.');
  }

  const saved = flySpritesApi('/v1/oauth/connections/custom_api', {
    method: 'POST',
    body: connectorPayload,
    org,
    redactSecrets: [accessToken],
  });
  const conn = saved?.connection ?? saved;
  const connId = conn?.id || '';
  const gatewayUrl = gatewayUrlForConnection({ id: connId, provider: conn?.provider || 'custom_api' });
  enforceAndVerifyPolicy(connId, org);

  // LinkedIn's Images API returns uploadUrl on https://www.linkedin.com/dms-uploads/...;
  // provision a companion connector scoped to the same Sprite labels so binary PUTs stay zero-secret.
  const uploadPayload = {
    name: CONNECTOR_NAMES.linkedinUpload,
    description: 'AI Trends Daily LinkedIn image upload gateway (www.linkedin.com, rotatable)',
    base_api_url: 'https://www.linkedin.com',
    access_token: accessToken,
    auth_method: 'header',
    auth_header_prefix: 'Bearer',
    auth_custom_header_name: 'Authorization',
    access_policy: buildAccessPolicy(),
  };
  const savedUpload = flySpritesApi('/v1/oauth/connections/custom_api', {
    method: 'POST',
    body: uploadPayload,
    org,
    redactSecrets: [accessToken],
  });
  const uploadConn = savedUpload?.connection ?? savedUpload;
  const uploadConnId = uploadConn?.id || '';
  const uploadGatewayUrl = gatewayUrlForConnection({
    id: uploadConnId,
    provider: uploadConn?.provider || 'custom_api',
  });
  enforceAndVerifyPolicy(uploadConnId, org);

  const metaPatch = {
    linkedinGatewayUrl: gatewayUrl,
    linkedinUploadGatewayUrl: uploadGatewayUrl,
    ...(personUrn ? { personUrn } : {}),
    ...(expiresAt ? { tokenExpiresAt: expiresAt } : {}),
  };
  writeSpriteConfig(sprite, metaPatch, { org });
  console.log(`SYNCED non-secret metadata on sprite '${sprite}' (${Object.keys(metaPatch).join(', ')})`);

  if (!options['skip-test']) {
    const checkOut = verifyLinkedInViaSprite(sprite, org, gatewayUrl, connId);
    console.log(`SPRITE GATEWAY CHECK: ${checkOut}`);
  }

  // Zero-downtime cleanup: remove any superseded connector IDs after new ones are verified.
  for (const old of existingBefore) {
    if (old.id && old.id !== connId) {
      flySpritesApi(`/v1/oauth/connections/${encodeURIComponent(old.id)}`, { method: 'DELETE', org });
      console.log(`REMOVED superseded linkedin connector id=${old.id}`);
    }
  }
  for (const old of existingUploadBefore) {
    if (old.id && old.id !== uploadConnId) {
      flySpritesApi(`/v1/oauth/connections/${encodeURIComponent(old.id)}`, { method: 'DELETE', org });
      console.log(`REMOVED superseded linkedin-upload connector id=${old.id}`);
    }
  }
  console.log(`ROTATED connectors '${CONNECTOR_NAMES.linkedin}' (id=${connId}) + '${CONNECTOR_NAMES.linkedinUpload}' (id=${uploadConnId}), labels=${SPRITE_LABELS.join(',')}`);
}

async function rotateGithub(options) {
  const sprite = options.sprite || DEFAULT_SPRITE;
  const org = options.org || null;
  const repo = options.repo || DEFAULT_REPO;
  const pat = await readSecretValue({
    label: `GitHub fine-grained PAT (contents:write on ${repo})`,
    useStdin: Boolean(options.stdin),
  });

  const existingBefore = findConnectionsForSecret(listConnections(org), 'github');
  const connectorPayload = {
    name: CONNECTOR_NAMES.github,
    description: `GitHub REST API commit token for ${repo} (rotatable)`,
    base_api_url: 'https://api.github.com',
    access_token: pat,
    auth_method: 'header',
    auth_header_prefix: 'Bearer',
    auth_custom_header_name: 'Authorization',
    test_url: `https://api.github.com/repos/${repo}`,
    access_policy: buildAccessPolicy(),
  };

  if (!options['skip-test']) {
    console.log(`Testing GitHub PAT against https://api.github.com/repos/${repo}...`);
    testCustomApiConnector(connectorPayload, org, pat);
    console.log('Pre-rotation credential test PASSED.');
  }

  const saved = flySpritesApi('/v1/oauth/connections/custom_api', {
    method: 'POST',
    body: connectorPayload,
    org,
    redactSecrets: [pat],
  });
  const conn = saved?.connection ?? saved;
  const connId = conn?.id || '';
  const gatewayUrl = gatewayUrlForConnection({ id: connId, provider: conn?.provider || 'custom_api' });
  enforceAndVerifyPolicy(connId, org);

  writeSpriteConfig(sprite, { githubGatewayUrl: gatewayUrl }, { org });
  console.log(`SYNCED githubGatewayUrl on sprite '${sprite}'`);

  if (!options['skip-test']) {
    const checkOut = verifyGithubViaSprite(sprite, org, gatewayUrl, repo, connId);
    console.log(`SPRITE GATEWAY CHECK: ${checkOut}`);
  }

  for (const old of existingBefore) {
    if (old.id && old.id !== connId) {
      flySpritesApi(`/v1/oauth/connections/${encodeURIComponent(old.id)}`, { method: 'DELETE', org });
      console.log(`REMOVED superseded github connector id=${old.id}`);
    }
  }
  console.log(`ROTATED connector '${CONNECTOR_NAMES.github}' (id=${connId}, labels=${SPRITE_LABELS.join(',')})`);
}

async function rotateGemini(options) {
  const sprite = options.sprite || DEFAULT_SPRITE;
  const org = options.org || null;
  const apiKey = await readSecretValue({ label: 'Gemini API key', useStdin: Boolean(options.stdin) });

  const existingBefore = findConnectionsForSecret(listConnections(org), 'gemini');
  // POST /v1/oauth/connections/api_key validates the key upstream before saving.
  const saved = flySpritesApi('/v1/oauth/connections/api_key', {
    method: 'POST',
    body: {
      provider: 'gemini',
      api_key: apiKey,
      access_policy: buildAccessPolicy(),
    },
    org,
    redactSecrets: [apiKey],
  });
  const conn = saved?.connection ?? saved;
  const newId = conn?.id || '';
  const gatewayUrl = gatewayUrlForConnection({ id: newId, provider: conn?.provider || 'gemini' });

  try {
    enforceAndVerifyPolicy(newId, org);
    writeSpriteConfig(sprite, { geminiGatewayUrl: gatewayUrl }, { org });
    console.log(`SYNCED geminiGatewayUrl on sprite '${sprite}'`);
  } catch (err) {
    // Roll back the new connector if policy/config sync failed, keeping old connectors intact.
    if (newId && !existingBefore.some((old) => old.id === newId)) {
      try {
        flySpritesApi(`/v1/oauth/connections/${encodeURIComponent(newId)}`, { method: 'DELETE', org });
      } catch {
        // Best-effort rollback.
      }
    }
    throw err;
  }

  // Delete superseded Gemini connectors ONLY AFTER new policy + Sprite config succeeded.
  for (const old of existingBefore) {
    if (old.id && old.id !== newId) {
      flySpritesApi(`/v1/oauth/connections/${encodeURIComponent(old.id)}`, { method: 'DELETE', org });
      console.log(`REMOVED superseded gemini connector id=${old.id}`);
    }
  }
  console.log(`ROTATED connector 'gemini' (id=${newId}, labels=${SPRITE_LABELS.join(',')})`);
}

async function rotateOllama(options) {
  const sprite = options.sprite || DEFAULT_SPRITE;
  const org = options.org || null;
  const apiKey = await readSecretValue({ label: 'Ollama Cloud API key (ollama.com/settings/keys)', useStdin: Boolean(options.stdin) });

  const existingBefore = findConnectionsForSecret(listConnections(org), 'ollama');
  const saved = flySpritesApi('/v1/oauth/connections/api_key', {
    method: 'POST',
    body: {
      provider: 'ollama',
      api_key: apiKey,
      access_policy: buildAccessPolicy(),
    },
    org,
    redactSecrets: [apiKey],
  });
  const conn = saved?.connection ?? saved;
  const newId = conn?.id || '';
  const gatewayUrl = gatewayUrlForConnection({ id: newId, provider: conn?.provider || 'ollama' });

  try {
    enforceAndVerifyPolicy(newId, org);
    writeSpriteConfig(sprite, { ollamaGatewayUrl: gatewayUrl }, { org });
    console.log(`SYNCED ollamaGatewayUrl on sprite '${sprite}'`);
  } catch (err) {
    if (newId && !existingBefore.some((old) => old.id === newId)) {
      try {
        flySpritesApi(`/v1/oauth/connections/${encodeURIComponent(newId)}`, { method: 'DELETE', org });
      } catch {
        // Best-effort rollback.
      }
    }
    throw err;
  }

  for (const old of existingBefore) {
    if (old.id && old.id !== newId) {
      flySpritesApi(`/v1/oauth/connections/${encodeURIComponent(old.id)}`, { method: 'DELETE', org });
      console.log(`REMOVED superseded ollama connector id=${old.id}`);
    }
  }
  console.log(`ROTATED connector 'ollama' (id=${newId}, labels=${SPRITE_LABELS.join(',')})`);
}

function resolveFlyOrgSlug(sprite, explicitOrg) {
  if (explicitOrg) return explicitOrg;
  // Resolve the org owning the Sprite via fly orgs list matched against sprite info.
  const info = spawnSync('fly', ['sprites', 'info', '-s', sprite, '--json'], {
    encoding: 'utf8',
    env: { ...process.env, FLY_NO_UPDATE_CHECK: '1' },
  });
  const orgsRes = spawnSync('fly', ['orgs', 'list', '--json'], {
    encoding: 'utf8',
    env: { ...process.env, FLY_NO_UPDATE_CHECK: '1' },
  });
  let orgSlugs = [];
  if (orgsRes.status === 0) {
    try {
      const parsed = JSON.parse(orgsRes.stdout);
      orgSlugs = Array.isArray(parsed) ? parsed.map((o) => o.slug).filter(Boolean) : Object.keys(parsed);
    } catch {
      orgSlugs = [];
    }
  }
  if (orgSlugs.length === 1) return orgSlugs[0];
  if (info.status === 0) {
    try {
      const spriteInfo = JSON.parse(info.stdout);
      if (spriteInfo.organization && orgSlugs.includes(spriteInfo.organization)) {
        return spriteInfo.organization;
      }
    } catch {
      // Fall through to explicit prompt.
    }
  }
  throw new UsageError(
    `Multiple Fly organizations detected (${orgSlugs.join(', ')}); pass --org <slug> explicitly`,
  );
}

function listActiveTriggerTokens(flyOrg, sprite) {
  const prefix = `${sprite}-trigger-`;
  const res = spawnSync('fly', ['tokens', 'list', '--org', flyOrg, '--json'], {
    encoding: 'utf8',
    env: { ...process.env, FLY_NO_UPDATE_CHECK: '1' },
  });
  if (res.status !== 0) return [];
  try {
    const parsed = JSON.parse(res.stdout);
    const list = Array.isArray(parsed) ? parsed : [];
    return list.filter((t) => typeof t.name === 'string' && t.name.startsWith(prefix) && !t.revoked_at);
  } catch {
    return [];
  }
}

function revokeFlyTokens(tokens) {
  for (const t of tokens) {
    if (!t.id) continue;
    const r = spawnSync('fly', ['tokens', 'revoke', t.id], {
      encoding: 'utf8',
      env: { ...process.env, FLY_NO_UPDATE_CHECK: '1' },
    });
    if (r.status === 0) {
      console.log(`REVOKED Fly trigger token '${t.name}' (id=${t.id})`);
    } else {
      console.warn(`WARN: failed to revoke Fly token '${t.name}' (id=${t.id}): ${(r.stderr || r.stdout).trim()}`);
    }
  }
}

function rotateTriggerToken(options) {
  const sprite = options.sprite || DEFAULT_SPRITE;
  const repo = options.repo || DEFAULT_REPO;
  const flyOrg = resolveFlyOrgSlug(sprite, options.org || null);
  const allowV1 = Boolean(options['allow-unrestricted-v1']);
  const expiry = options.expiry || (allowV1 ? '720h' : '2160h');
  if (!/^\d+[hm]$/i.test(expiry)) {
    throw new UsageError(`Invalid --expiry '${expiry}'; expected duration such as 720h or 2160h`);
  }

  const priorTokens = listActiveTriggerTokens(flyOrg, sprite);
  const stamp = new Date().toISOString().replace(/[:.]/g, '-');
  const tokenName = `${sprite}-trigger-${stamp}`;

  const baseArgs = ['tokens', 'create', 'sprites', '--org', flyOrg, '--name', tokenName, '--expiry', expiry, '--json'];
  const narrowedArgs = [...baseArgs, '--sprite', `${sprite}=read,exec,start`];

  let res = spawnSync('fly', allowV1 ? baseArgs : narrowedArgs, {
    encoding: 'utf8',
    env: { ...process.env, FLY_NO_UPDATE_CHECK: '1' },
  });
  if (res.error) throw new Error(`Could not invoke fly tokens create: ${res.error.message}`);

  if (res.status !== 0 && !allowV1 && /Sprites 1 tokens.*can't be narrowed/i.test(`${res.stderr}\n${res.stdout}`)) {
    throw new Error(
      `Organization '${flyOrg}' runs Sprites 1, which does not support narrowed trigger tokens.\n` +
        'Options:\n' +
        '  1. (Recommended) Switch the org to Sprites 2 in the Fly.io dashboard for native cron automations & narrowed tokens.\n' +
        `  2. Opt in explicitly to a short-lived (30d default) Sprites 1 org token:\n` +
        `     npm run sprite:rotate -- --secret trigger --allow-unrestricted-v1 --org ${flyOrg}`,
    );
  }
  if (res.status !== 0) {
    throw new Error(`fly tokens create sprites failed: ${(res.stderr || res.stdout).trim()}`);
  }

  const created = parseApiJson(res.stdout, 'fly tokens create sprites');
  const token = created?.token;
  if (!token || typeof token !== 'string') {
    throw new Error('fly tokens create sprites did not return a token');
  }

  // Push secret to GitHub Actions over stdin (never argv, never printed).
  try {
    runGh(['secret', 'set', 'SPRITE_TRIGGER_TOKEN', '--repo', repo], token);
  } catch (err) {
    // Roll back newly minted Fly token if GitHub secret update fails.
    const minted = listActiveTriggerTokens(flyOrg, sprite).filter((t) => t.name === tokenName);
    revokeFlyTokens(minted);
    throw err;
  }

  const hoursMatch = /^(\d+)h$/i.exec(expiry);
  const expiresAt = hoursMatch
    ? new Date(Date.now() + Number(hoursMatch[1]) * 3_600_000).toISOString()
    : '';
  if (expiresAt) {
    runGh(['variable', 'set', 'SPRITE_TRIGGER_EXPIRES_AT', '--repo', repo, '--body', expiresAt]);
  }
  runGh(['variable', 'set', 'SPRITE_NAME', '--repo', repo, '--body', sprite]);

  const existingVars = JSON.parse(runGh(['variable', 'list', '--repo', repo, '--json', 'name,value']));
  if (!existingVars.some((v) => v.name === 'SPRITE_AUTOPUBLISH')) {
    runGh(['variable', 'set', 'SPRITE_AUTOPUBLISH', '--repo', repo, '--body', 'false']);
  }

  // Revoke all superseded trigger tokens now that the new one is stored in GitHub.
  revokeFlyTokens(priorTokens);

  const scopeDesc = allowV1 ? 'org-wide (Sprites 1, short-lived)' : `${sprite}=read,exec,start (narrowed)`;
  console.log(`ROTATED GitHub Actions secret SPRITE_TRIGGER_TOKEN on ${repo} (name=${tokenName}, scope=${scopeDesc}, expiry=${expiry})`);
  if (expiresAt) console.log(`  expires: ${expiresAt}`);
}

const UPSTREAM_REVOKE_HINT = {
  linkedin: 'Also revoke the LinkedIn app/token under LinkedIn Settings -> Data privacy -> Permitted services if compromised.',
  github: 'Also revoke the GitHub fine-grained PAT under GitHub Settings -> Developer settings -> Personal access tokens if compromised.',
  gemini: 'Also delete/rotate the Gemini API key in Google AI Studio if compromised.',
  ollama: 'Also delete/rotate the Ollama Cloud API key at https://ollama.com/settings/keys if compromised.',
};

function revokeSecret(options) {
  const secret = options.secret;
  const sprite = options.sprite || DEFAULT_SPRITE;
  const org = options.org || null;

  if (secret === 'trigger') {
    const flyOrg = resolveFlyOrgSlug(sprite, org);
    const active = listActiveTriggerTokens(flyOrg, sprite);
    if (active.length === 0) {
      console.log(`NO_MATCH: no active '${sprite}-trigger-*' Fly tokens found in org '${flyOrg}'`);
      return;
    }
    revokeFlyTokens(active);
    return;
  }

  if (!CONNECTOR_NAMES[secret] || secret === 'linkedinUpload') {
    throw new UsageError('Pass --secret linkedin | github | gemini | ollama | trigger');
  }
  const connections = listConnections(org);
  const matches = [
    ...findConnectionsForSecret(connections, secret),
    ...(secret === 'linkedin' ? findConnectionsForSecret(connections, 'linkedinUpload') : []),
  ];
  if (matches.length === 0) {
    console.log(`NO_MATCH: no active Fly connector found for '${secret}'`);
  } else {
    for (const conn of matches) {
      flySpritesApi(`/v1/oauth/connections/${encodeURIComponent(conn.id)}`, { method: 'DELETE', org });
      console.log(`DISCONNECTED Fly connector '${conn.provider_account_name || conn.name || conn.provider}' (id=${conn.id}) — Sprite gateway access revoked immediately.`);
    }
  }
  if (secret === 'github') {
    const builtIn = connections.filter((c) => c.provider === 'github');
    if (builtIn.length > 0) {
      console.warn(`WARN: organization also has ${builtIn.length} built-in GitHub OAuth connector(s); remove in Fly dashboard if unused.`);
    }
  }
  const cfgPatch = secret === 'linkedin'
    ? { linkedinGatewayUrl: null, linkedinUploadGatewayUrl: null }
    : { [`${secret}GatewayUrl`]: null };
  try {
    writeSpriteConfig(sprite, cfgPatch, { org });
  } catch {
    // Sprite may not exist yet.
  }
  console.log(`NOTE: ${UPSTREAM_REVOKE_HINT[secret]}`);
}

function showStatus(options) {
  const sprite = options.sprite || DEFAULT_SPRITE;
  const org = options.org || null;
  const repo = options.repo || DEFAULT_REPO;
  const connections = listConnections(org);
  let nonCompliant = 0;

  console.log(`=== Fly Sprites Connectors (org=${org || 'default'}) ===`);
  for (const kind of ['linkedin', 'linkedinUpload', 'github', 'ollama', 'gemini']) {
    const matches = findConnectionsForSecret(connections, kind);
    if (matches.length === 0) {
      const optional = kind === 'gemini' || kind === 'ollama';
      console.log(`  ${kind.padEnd(15)} NOT CONFIGURED${optional ? ' (optional)' : ' (required)'}`);
      continue;
    }
    for (const m of matches) {
      const label = m.provider_account_name || m.name || m.provider;
      const compliant = isPolicyCompliant(m.access_policy);
      if (!compliant) nonCompliant += 1;
      const policyTag = compliant ? 'COMPLIANT' : 'NON-COMPLIANT';
      console.log(`  ${kind.padEnd(15)} CONNECTED id=${m.id} name=${label} policy=${policyTag} ${JSON.stringify(m.access_policy ?? null)}`);
    }
  }

  console.log(`\n=== Sprite Non-Secret Config (${sprite}:${SPRITE_CONFIG_PATH}) ===`);
  try {
    const cfg = readSpriteConfig(sprite, org, { allowMissing: true });
    if (Object.keys(cfg).length === 0) {
      console.log('  (not yet configured)');
    } else {
      const days = cfg.tokenExpiresAt ? Math.floor((Date.parse(cfg.tokenExpiresAt) - Date.now()) / 86_400_000) : null;
      console.log(`  repo:             ${cfg.repo ?? '(unset)'}@${cfg.branch ?? 'main'}`);
      console.log(`  visibility:       ${cfg.visibility ?? 'PUBLIC'}`);
      console.log(`  personUrn:        ${cfg.personUrn ?? '(unset)'}`);
      console.log(`  tokenExpiresAt:   ${cfg.tokenExpiresAt ?? '(unset)'}${Number.isFinite(days) ? ` (${days} days left)` : ''}`);
      console.log(`  linkedinGateway:  ${cfg.linkedinGatewayUrl ? 'configured' : 'unset'}`);
      console.log(`  linkedinUploadGw: ${cfg.linkedinUploadGatewayUrl ? 'configured' : 'unset'}`);
      console.log(`  githubGateway:    ${cfg.githubGatewayUrl ? 'configured' : 'unset'}`);
      console.log(`  ollamaGateway:    ${cfg.ollamaGatewayUrl ? 'configured' : 'unset'} (model=${cfg.polishModel ?? 'deepseek-v4.1-flash:1214'})`);
      console.log(`  geminiGateway:    ${cfg.geminiGatewayUrl ? 'configured' : 'optional-unset'}`);
    }
  } catch (err) {
    console.log(`  ERROR: ${err.message}`);
  }

  console.log(`\n=== Daily Trigger Status (${repo}) ===`);
  try {
    const secrets = JSON.parse(runGh(['secret', 'list', '--repo', repo, '--json', 'name,updatedAt']));
    const trig = secrets.find((s) => s.name === 'SPRITE_TRIGGER_TOKEN');
    const vars = JSON.parse(runGh(['variable', 'list', '--repo', repo, '--json', 'name,value']));
    const auto = vars.find((v) => v.name === 'SPRITE_AUTOPUBLISH')?.value ?? 'false';
    const exp = vars.find((v) => v.name === 'SPRITE_TRIGGER_EXPIRES_AT')?.value ?? '(unset)';
    console.log(`  SPRITE_TRIGGER_TOKEN:      ${trig ? `SET (updated ${trig.updatedAt})` : 'NOT SET'}`);
    console.log(`  SPRITE_TRIGGER_EXPIRES_AT: ${exp}`);
    console.log(`  SPRITE_AUTOPUBLISH:        ${auto}`);
  } catch {
    console.log('  (gh CLI unavailable or unauthenticated)');
  }

  if (nonCompliant > 0) {
    throw new Error(`${nonCompliant} connector(s) have non-compliant access_policy; re-rotate to enforce deny-by-default labels`);
  }
}

const SPEC = {
  status: { flags: [], values: ['sprite', 'org', 'repo'] },
  rotate: {
    flags: ['stdin', 'skip-test', 'allow-unrestricted-v1'],
    values: ['secret', 'from-file', 'person-urn', 'expires-at', 'repo', 'sprite', 'org', 'expiry'],
  },
  revoke: { flags: [], values: ['secret', 'sprite', 'org'] },
  'sync-config': {
    flags: [],
    values: ['sprite', 'org', 'person-urn', 'expires-at', 'visibility', 'repo', 'branch'],
  },
};

async function main() {
  const { command, options } = parseCommand(process.argv, SPEC);
  if (command === 'status') {
    showStatus(options);
    return;
  }
  if (command === 'revoke') {
    revokeSecret(options);
    return;
  }
  if (command === 'sync-config') {
    const sprite = options.sprite || DEFAULT_SPRITE;
    const merged = writeSpriteConfig(
      sprite,
      {
        personUrn: options['person-urn'],
        tokenExpiresAt: options['expires-at'],
        visibility: options.visibility,
        repo: options.repo,
        branch: options.branch,
      },
      { org: options.org || null },
    );
    console.log(`UPDATED ${sprite}:${SPRITE_CONFIG_PATH}`);
    console.log(JSON.stringify(merged, null, 2));
    return;
  }
  if (command === 'rotate') {
    const secret = options.secret;
    if (secret === 'linkedin') return rotateLinkedIn(options);
    if (secret === 'github') return rotateGithub(options);
    if (secret === 'gemini') return rotateGemini(options);
    if (secret === 'ollama') return rotateOllama(options);
    if (secret === 'trigger') return rotateTriggerToken(options);
    throw new UsageError('Pass --secret linkedin | github | gemini | ollama | trigger');
  }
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
