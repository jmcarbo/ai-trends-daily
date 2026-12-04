// Checks or renews the LinkedIn access token, then updates the GitHub
// repository secrets/variables used by the publish workflow.
//
//   node scripts/linkedin_renew.mjs --check [--min-days 14]
//   node scripts/linkedin_renew.mjs [--force] [--min-days 14] [--repo owner/name] [--no-gh]
//
// The token is never printed and is passed to `gh` over stdin, never argv.
import { spawnSync } from 'node:child_process';
import { chmodSync, existsSync, readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const TOKEN_FILE = process.env.LINKEDIN_TOKEN_FILE ?? path.join(ROOT, '.secrets/linkedin-token.json');

function arg(name, fallback = undefined) {
  const inline = process.argv.find((value) => value.startsWith(`--${name}=`));
  if (inline) return inline.slice(name.length + 3);
  const i = process.argv.indexOf(`--${name}`);
  if (i === -1) return fallback;
  const value = process.argv[i + 1];
  if (!value || value.startsWith('-')) throw new Error(`--${name} needs a value`);
  return value;
}

function flag(name) {
  return process.argv.includes(`--${name}`);
}

function loadAuth() {
  const token = process.env.LINKEDIN_ACCESS_TOKEN;
  const personUrn = process.env.LINKEDIN_PERSON_URN;
  if (token && personUrn) {
    return { accessToken: token, personUrn, expiresAt: process.env.LINKEDIN_TOKEN_EXPIRES_AT ?? '' };
  }
  if (!existsSync(TOKEN_FILE)) return null;
  return JSON.parse(readFileSync(TOKEN_FILE, 'utf8'));
}

function daysLeft(expiresAt) {
  if (!expiresAt) return null;
  const time = Date.parse(expiresAt);
  if (!Number.isFinite(time)) return null;
  return Math.floor((time - Date.now()) / 86_400_000);
}

function gh(args, input) {
  const result = spawnSync('gh', args, { input, encoding: 'utf8' });
  if (result.status !== 0) {
    throw new Error(`gh ${args.slice(0, 2).join(' ')} failed: ${(result.stderr || result.stdout).trim()}`);
  }
  return result.stdout.trim();
}

function currentRepo() {
  const explicit = arg('repo');
  if (explicit) return explicit;
  const detected = spawnSync('gh', ['repo', 'view', '--json', 'nameWithOwner', '-q', '.nameWithOwner'], { encoding: 'utf8' });
  if (detected.status !== 0) throw new Error('could not detect the GitHub repo; pass --repo owner/name');
  return detected.stdout.trim();
}

function updateGithub(token, repo) {
  if (!token.expiresAt) throw new Error('refusing to store a token without expiresAt');
  // Secrets are written over stdin so they never appear in argv or logs.
  gh(['secret', 'set', 'LINKEDIN_ACCESS_TOKEN', '--repo', repo], token.accessToken);
  gh(['variable', 'set', 'LINKEDIN_PERSON_URN', '--repo', repo, '--body', token.personUrn]);
  gh(['variable', 'set', 'LINKEDIN_TOKEN_EXPIRES_AT', '--repo', repo, '--body', token.expiresAt]);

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
  });
  return response.status;
}

async function main() {
  const checkOnly = flag('check');
  const syncOnly = flag('sync');
  const minDays = Number(arg('min-days', '14'));
  if (!Number.isFinite(minDays) || minDays < 0) throw new Error('--min-days must be a non-negative number');

  const token = loadAuth();
  if (!token) {
    console.error('NO TOKEN: run `node scripts/linkedin_oauth.mjs` first, or set LINKEDIN_ACCESS_TOKEN + LINKEDIN_PERSON_URN.');
    process.exit(1);
  }

  const days = daysLeft(token.expiresAt);
  const when = token.expiresAt || 'unknown expiry';
  console.log(`TOKEN ${token.personUrn} · expires ${when}${days === null ? '' : ` (${days} days left)`}`);

  if (syncOnly) {
    if (flag('no-gh')) throw new Error('--sync needs GitHub; remove --no-gh');
    if (!token.expiresAt) throw new Error('token has no expiresAt; run linkedin:auth again');
    updateGithub(token, currentRepo());
    return;
  }

  if (checkOnly) {
    if (flag('require-expiry') && days === null) {
      console.error('TOKEN EXPIRY UNKNOWN: set LINKEDIN_TOKEN_EXPIRES_AT or run the renewal script.');
      process.exit(1);
    }
    if (flag('live') || days === null) {
      const status = await validateLive(token);
      if (status !== 200) {
        console.error(`TOKEN INVALID: /v2/userinfo returned ${status}`);
        process.exit(1);
      }
    }
    if (days !== null && days < minDays) {
      console.error(`TOKEN RENEWAL DUE: ${days} days left, threshold ${minDays}. Run: node scripts/linkedin_renew.mjs`);
      process.exit(1);
    }
    console.log(`TOKEN OK: ${days === null ? 'valid (expiry unknown)' : `${days} days left`} (threshold ${minDays})`);
    return;
  }

  if (days !== null && days >= minDays && !flag('force')) {
    console.log(`TOKEN FRESH: nothing to do (${days} days left; use --force to renew anyway)`);
    return;
  }

  console.log('RENEWING: opening the LinkedIn consent flow in Chrome…');
  const oauth = spawnSync(process.execPath, [path.join(ROOT, 'scripts/linkedin_oauth.mjs')], { stdio: 'inherit' });
  if (oauth.status !== 0) throw new Error('OAuth renewal failed');

  const renewed = JSON.parse(readFileSync(TOKEN_FILE, 'utf8'));
  chmodSync(TOKEN_FILE, 0o600);

  if (flag('no-gh')) {
    console.log('LOCAL TOKEN RENEWED (GitHub not updated because --no-gh)');
    return;
  }

  updateGithub(renewed, currentRepo());
  console.log('DONE: access token valid until', renewed.expiresAt);
}

main().catch((error) => {
  console.error('ERROR', error.message);
  process.exit(1);
});
