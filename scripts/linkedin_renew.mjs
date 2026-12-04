// Checks or renews the LinkedIn access token, then updates the GitHub
// repository secrets/variables used by the publish workflow.
//
//   node scripts/linkedin_renew.mjs --check [--min-days 14] [--live]
//   node scripts/linkedin_renew.mjs [--force] [--min-days 14] [--repo owner/name] [--no-gh]
//   node scripts/linkedin_renew.mjs --sync [--repo owner/name]
//
// The token is never printed and is passed to `gh` over stdin, never argv.
import { spawnSync } from 'node:child_process';
import { chmodSync, existsSync, readFileSync, realpathSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';
import { parseOptions, UsageError } from './lib/cli.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const TOKEN_FILE = path.isAbsolute(process.env.LINKEDIN_TOKEN_FILE ?? '')
  ? process.env.LINKEDIN_TOKEN_FILE
  : path.join(ROOT, process.env.LINKEDIN_TOKEN_FILE ?? '.secrets/linkedin-token.json');

let OPTIONS = {};

function loadAuth() {
  const token = process.env.LINKEDIN_ACCESS_TOKEN;
  const personUrn = process.env.LINKEDIN_PERSON_URN;
  if (token || personUrn) {
    if (!token || !personUrn) {
      throw new Error('set both LINKEDIN_ACCESS_TOKEN and LINKEDIN_PERSON_URN, or neither');
    }
    return { accessToken: token, personUrn, expiresAt: process.env.LINKEDIN_TOKEN_EXPIRES_AT ?? '' };
  }
  if (!existsSync(TOKEN_FILE)) return null;
  const stored = JSON.parse(readFileSync(TOKEN_FILE, 'utf8'));
  if (typeof stored?.accessToken !== 'string' || !stored.accessToken || typeof stored?.personUrn !== 'string' || !stored.personUrn) {
    throw new Error(`invalid token file ${TOKEN_FILE}: missing accessToken or personUrn`);
  }
  return stored;
}

function fail(message) {
  console.error(process.env.GITHUB_ACTIONS ? `::error::${message}` : message);
  process.exit(1);
}

function daysLeft(expiresAt) {
  if (!expiresAt) return null;
  const time = Date.parse(expiresAt);
  if (!Number.isFinite(time)) return null;
  return Math.floor((time - Date.now()) / 86_400_000);
}

function gh(args, input) {
  const result = spawnSync('gh', args, { input, encoding: 'utf8', cwd: ROOT });
  if (result.error) throw new Error(`could not run gh: ${result.error.message}`);
  if (result.status !== 0) {
    throw new Error(`gh ${args.slice(0, 2).join(' ')} failed: ${(result.stderr || result.stdout).trim()}`);
  }
  return result.stdout.trim();
}

function currentRepo() {
  if (OPTIONS.repo) return OPTIONS.repo;
  const detected = spawnSync('gh', ['repo', 'view', '--json', 'nameWithOwner', '-q', '.nameWithOwner'], {
    encoding: 'utf8',
    cwd: ROOT,
  });
  if (detected.error) throw new Error(`could not run gh: ${detected.error.message}`);
  if (detected.status !== 0) throw new Error('could not detect the GitHub repo; pass --repo owner/name');
  return detected.stdout.trim();
}

function updateGithub(token, repo) {
  if (!token.expiresAt) throw new Error('refusing to store a token without expiresAt');
  // Secrets are written over stdin so they never appear in argv or logs.
  gh(['secret', 'set', 'LINKEDIN_ACCESS_TOKEN', '--repo', repo], token.accessToken);
  gh(['variable', 'set', 'LINKEDIN_PERSON_URN', '--repo', repo, '--body', token.personUrn]);
  gh(['variable', 'set', 'LINKEDIN_TOKEN_EXPIRES_AT', '--repo', repo, '--body', token.expiresAt]);
  if (token.scope) {
    gh(['variable', 'set', 'LINKEDIN_SCOPE', '--repo', repo, '--body', token.scope]);
  }

  const variables = JSON.parse(gh(['variable', 'list', '--repo', repo, '--json', 'name,value']));
  const has = (name) => variables.some((entry) => entry.name === name);
  if (!has('LINKEDIN_AUTOPUBLISH')) {
    gh(['variable', 'set', 'LINKEDIN_AUTOPUBLISH', '--repo', repo, '--body', 'false']);
  }
  if (!has('LINKEDIN_VISIBILITY')) {
    gh(['variable', 'set', 'LINKEDIN_VISIBILITY', '--repo', repo, '--body', 'PUBLIC']);
  }

  const secrets = JSON.parse(gh(['secret', 'list', '--repo', repo, '--json', 'name']));
  if (!secrets.some((entry) => entry.name === 'LINKEDIN_ACCESS_TOKEN')) {
    throw new Error('LINKEDIN_ACCESS_TOKEN was not stored');
  }
  const stored = JSON.parse(gh(['variable', 'list', '--repo', repo, '--json', 'name,value']));
  const expires = stored.find((entry) => entry.name === 'LINKEDIN_TOKEN_EXPIRES_AT');
  if (!expires || expires.value !== token.expiresAt) {
    throw new Error('LINKEDIN_TOKEN_EXPIRES_AT was not stored');
  }
  console.log(`GITHUB UPDATED ${repo}: secret LINKEDIN_ACCESS_TOKEN, variables LINKEDIN_PERSON_URN + LINKEDIN_TOKEN_EXPIRES_AT`);
}

async function validateLive(token) {
  const response = await fetch('https://api.linkedin.com/v2/userinfo', {
    headers: { Authorization: `Bearer ${token.accessToken}` },
    signal: AbortSignal.timeout(20_000),
  });
  return response.status;
}

async function main() {
  try {
    OPTIONS = parseOptions(process.argv, 2, {
      flags: ['check', 'sync', 'force', 'no-gh', 'live', 'require-expiry'],
      values: ['min-days', 'repo'],
    });
  } catch (error) {
    console.error('ERROR', error.message);
    process.exit(error instanceof UsageError ? 2 : 1);
  }

  const checkOnly = Boolean(OPTIONS.check);
  const syncOnly = Boolean(OPTIONS.sync);
  if (checkOnly && syncOnly) throw new Error('--check and --sync are mutually exclusive');
  const minDays = OPTIONS['min-days'] === undefined ? 14 : Number(OPTIONS['min-days']);
  if (!Number.isInteger(minDays) || minDays < 0) throw new Error('--min-days must be a non-negative integer');

  const token = loadAuth();
  if (!token) {
    fail('NO TOKEN: run `node scripts/linkedin_oauth.mjs` first, or set LINKEDIN_ACCESS_TOKEN + LINKEDIN_PERSON_URN.');
  }

  const days = daysLeft(token.expiresAt);
  const when = token.expiresAt || 'unknown expiry';
  console.log(`TOKEN ${token.personUrn} · expires ${when}${days === null ? '' : ` (${days} days left)`}`);

  if (syncOnly) {
    if (OPTIONS['no-gh']) throw new Error('--sync needs GitHub; remove --no-gh');
    if (!token.expiresAt) throw new Error('token has no expiresAt; run linkedin:auth again');
    updateGithub(token, currentRepo());
    return;
  }

  if (checkOnly) {
    if (OPTIONS['require-expiry'] && days === null) {
      fail('TOKEN EXPIRY UNKNOWN: set LINKEDIN_TOKEN_EXPIRES_AT or run the renewal script.');
    }
    if (OPTIONS.live || days === null) {
      const status = await validateLive(token);
      if (status !== 200) {
        fail(`TOKEN INVALID: /v2/userinfo returned ${status}`);
      }
    }
    if (days !== null && days < minDays) {
      fail(`TOKEN RENEWAL DUE: ${days} days left, threshold ${minDays}. Run: node scripts/linkedin_renew.mjs`);
    }
    console.log(`TOKEN OK: ${days === null ? 'valid (expiry unknown)' : `${days} days left`} (threshold ${minDays})`);
    return;
  }

  if (days !== null && days >= minDays && !OPTIONS.force) {
    console.log(`TOKEN FRESH: nothing to do (${days} days left; use --force to renew anyway)`);
    return;
  }

  console.log('RENEWING: opening the LinkedIn consent flow in Chrome…');
  const oauth = spawnSync(process.execPath, [path.join(ROOT, 'scripts/linkedin_oauth.mjs')], {
    stdio: 'inherit',
    cwd: ROOT,
    env: { ...process.env, LINKEDIN_TOKEN_FILE: TOKEN_FILE },
  });
  if (oauth.error) throw new Error(`could not start OAuth: ${oauth.error.message}`);
  if (oauth.status !== 0) throw new Error('OAuth renewal failed');
  if (!existsSync(TOKEN_FILE)) throw new Error(`OAuth finished but ${TOKEN_FILE} is missing`);

  const renewed = JSON.parse(readFileSync(TOKEN_FILE, 'utf8'));
  chmodSync(TOKEN_FILE, 0o600);

  const oldExpiry = Date.parse(token.expiresAt ?? '');
  const newExpiry = Date.parse(renewed.expiresAt ?? '');
  if (!Number.isFinite(newExpiry) || (Number.isFinite(oldExpiry) && newExpiry <= oldExpiry)) {
    throw new Error('renewal returned a token that is not newer than the current one');
  }

  if (OPTIONS['no-gh']) {
    console.log('LOCAL TOKEN RENEWED (GitHub not updated because --no-gh)');
    return;
  }

  updateGithub(renewed, currentRepo());
  console.log('DONE: access token valid until', renewed.expiresAt);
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
    console.error(process.env.GITHUB_ACTIONS ? `::error::${error.message}` : `ERROR ${error.message}`);
    process.exit(error instanceof UsageError ? 2 : 1);
  });
}
