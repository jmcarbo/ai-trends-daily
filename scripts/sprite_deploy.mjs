#!/usr/bin/env node
// Idempotent provisioning, hardening, and scheduling for the AI Trends Daily Fly.io Sprite.
// Supports both Sprites 1 and Sprites 2 automatically.
//
// Usage:
//   node scripts/sprite_deploy.mjs [--sprite ai-trends-daily] [--org ORG] \
//     [--repo owner/name] [--branch main] [--cron "0 9 * * *"] [--timezone Europe/Madrid] \
//     [--visibility PUBLIC|CONNECTIONS] [--person-urn URN] [--expires-at ISO] \
//     [--resume | --pause] [--skip-bootstrap] [--skip-policy --allow-open-egress] \
//     [--skip-checkpoint]
import { spawnSync } from 'node:child_process';
import { existsSync, realpathSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseOptions, UsageError } from './lib/cli.mjs';
import { validateRepoAndBranch } from './github_commit_api.mjs';
import {
  DEFAULT_REPO,
  DEFAULT_SPRITE,
  SPRITE_LABELS,
  SPRITE_REPO_DIR,
  writeSpriteConfig,
} from './sprite_secrets.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const POLICY_FILE = path.join(ROOT, 'sprite/network-policy.json');
const AUTOMATION_NAME = 'daily-publish';

function run(cmd, args, { inherit = false, allowFail = false, input = undefined } = {}) {
  const res = spawnSync(cmd, args, {
    input,
    encoding: 'utf8',
    stdio: inherit ? 'inherit' : 'pipe',
    env: { ...process.env, FLY_NO_UPDATE_CHECK: '1', FLY_NO_PROMPT: '1' },
  });
  if (res.error) throw new Error(`Could not execute ${cmd}: ${res.error.message}`);
  if (res.status !== 0 && !allowFail) {
    const out = inherit
      ? ''
      : `\n${[res.stdout, res.stderr].filter((s) => s && s.trim()).join('\n').trim()}`;
    throw new Error(`${cmd} ${args.join(' ')} exited with ${res.status}${out}`);
  }
  return res;
}

function spriteExists(sprite, org) {
  const args = ['sprites', 'info', '-s', sprite, '--json'];
  if (org) args.push('-o', org);
  const res = run('fly', args, { allowFail: true });
  if (res.status === 0) return true;
  const combined = `${res.stdout ?? ''}\n${res.stderr ?? ''}`;
  if (/not found|no sprite|404/i.test(combined)) return false;
  throw new Error(`Could not query sprite '${sprite}': ${combined.trim()}`);
}

function detectGithubVar(name, repo) {
  const res = run('gh', ['variable', 'get', name, '--repo', repo], { allowFail: true });
  return res.status === 0 ? res.stdout.trim() : '';
}

function ensureSprite(sprite, org) {
  const orgFlags = org ? ['-o', org] : [];
  if (!spriteExists(sprite, org)) {
    console.log(`[1/6] Creating private Fly Sprite '${sprite}'...`);
    const createArgs = ['sprites', 'create', sprite, ...orgFlags, '--skip-console'];
    for (const label of SPRITE_LABELS) createArgs.push('--label', label);
    run('fly', createArgs, { inherit: true });
  } else {
    console.log(`[1/6] Sprite '${sprite}' already exists; reconciling config & labels...`);
  }

  const updateArgs = [
    'sprites',
    'config',
    'update',
    '-s',
    sprite,
    ...orgFlags,
    '--url-auth',
    'sprite',
    '--private-access',
    'admins',
  ];
  for (const label of SPRITE_LABELS) updateArgs.push('--label', label);
  run('fly', updateArgs, { inherit: true });
}

function applyNetworkPolicy(sprite, org) {
  if (!existsSync(POLICY_FILE)) {
    throw new Error(`Missing network policy file: ${POLICY_FILE}`);
  }
  const orgFlags = org ? ['-o', org] : [];
  run('fly', ['sprites', 'network-policy', 'set', '-s', sprite, ...orgFlags, '-f', POLICY_FILE, '--yes'], { inherit: true });
}

function bootstrapSprite(sprite, repo, branch, org) {
  const orgFlags = org ? ['-o', org] : [];
  console.log(`[2/6] Bootstrapping runtime & repository in '${sprite}'...`);
  // Reset policy only for bootstrap downloads, and ALWAYS re-apply inside finally.
  run('fly', ['sprites', 'network-policy', 'reset', '-s', sprite, ...orgFlags, '--yes'], { allowFail: false });

  const bootstrapScript = `
set -euo pipefail
REPO="$1"
BRANCH="$2"
REPO_DIR="$3"
REPO_URL="https://github.com/\${REPO}.git"

NODE_MAJOR="$(node -p 'Number(process.versions.node.split(".")[0])')"
[ "$NODE_MAJOR" -ge 22 ] || { echo "ERROR: Node >= 22 required, found $(node -v)"; exit 1; }
command -v git >/dev/null || { echo "ERROR: git missing"; exit 1; }
command -v flock >/dev/null || { echo "ERROR: flock missing"; exit 1; }

if [ -d "$REPO_DIR/.git" ]; then
  cd "$REPO_DIR"
  git remote set-url origin "$REPO_URL"
  git fetch --no-tags origin "refs/heads/$BRANCH:refs/remotes/origin/$BRANCH"
  git reset --hard "refs/remotes/origin/$BRANCH"
else
  mkdir -p "$(dirname "$REPO_DIR")"
  git clone --branch "$BRANCH" "$REPO_URL" "$REPO_DIR"
  cd "$REPO_DIR"
fi

PY_BASE=""
for c in python3 python3.13 python3.12 python3.11 python3.14; do
  if command -v "$c" >/dev/null 2>&1 \
     && "$c" -c 'import sys, venv, ensurepip; raise SystemExit(0 if sys.version_info[:2] >= (3,11) else 1)' 2>/dev/null; then
    PY_BASE="$(command -v "$c")"
    break
  fi
done
[ -n "$PY_BASE" ] || { echo "ERROR: Python >= 3.11 with ensurepip is required on the Sprite"; exit 1; }

if [ -d "$REPO_DIR/.venv" ]; then
  if ! "$REPO_DIR/.venv/bin/python" -c 'import sys; raise SystemExit(0 if sys.version_info[:2] >= (3,11) else 1)' 2>/dev/null \
     || ! "$REPO_DIR/.venv/bin/python" -m pip --version >/dev/null 2>&1; then
    echo "Rebuilding incomplete or outdated .venv..."
    rm -rf "$REPO_DIR/.venv"
  fi
fi
if [ ! -x "$REPO_DIR/.venv/bin/python" ]; then
  "$PY_BASE" -m venv "$REPO_DIR/.venv"
fi

"$REPO_DIR/.venv/bin/python" -m pip install -q --upgrade pip
"$REPO_DIR/.venv/bin/python" -m pip install -q -r "$REPO_DIR/requirements.txt"

if ! "$REPO_DIR/.venv/bin/python" -c 'from playwright.sync_api import sync_playwright; p=sync_playwright().start(); p.chromium.launch().close(); p.stop()' >/dev/null 2>&1; then
  echo "Installing Playwright Chromium + OS dependencies..."
  "$REPO_DIR/.venv/bin/python" -m playwright install chromium
  if command -v sudo >/dev/null 2>&1; then
    sudo -n "$REPO_DIR/.venv/bin/python" -m playwright install-deps chromium
  else
    "$REPO_DIR/.venv/bin/python" -m playwright install-deps chromium
  fi
fi

"$REPO_DIR/.venv/bin/python" -c 'from playwright.sync_api import sync_playwright; p=sync_playwright().start(); p.chromium.launch().close(); p.stop()'

# Install OpenCode v2 CLI for editorial copy polishing via Fly Sprites ollama connector.
export PATH="$HOME/.opencode/bin:$HOME/.local/bin:$PATH"
if ! command -v opencode >/dev/null 2>&1; then
  echo "Installing OpenCode v2 CLI..."
  curl -fsSL https://opencode.ai/v2/install | bash || npm install -g @opencode/cli@latest
fi
command -v opencode >/dev/null 2>&1 || { echo "ERROR: opencode installation failed"; exit 1; }
echo "BOOTSTRAP_OK: node=$(node -v) python=$("$REPO_DIR/.venv/bin/python" -V) opencode=$(opencode --version) chromium=ok"
`;

  const res = run(
    'fly',
    ['sprites', 'exec', '-s', sprite, ...orgFlags, '--', 'bash', '-s', '--', repo, branch, SPRITE_REPO_DIR],
    { input: bootstrapScript, inherit: false },
  );
  for (const line of (res.stdout || '').trim().split('\n').slice(-6)) {
    if (line.trim()) console.log(`      ${line.trim()}`);
  }
}

function configureAutomation(sprite, { org, cron, timezone, resume, pause }) {
  const orgFlags = org ? ['-o', org] : [];
  const probe = run('fly', ['sprites', 'automations', 'list', '-s', sprite, ...orgFlags, '--json'], { allowFail: true });
  const combined = `${probe.stdout ?? ''}\n${probe.stderr ?? ''}`;
  if (probe.status !== 0) {
    if (/Sprites 1/i.test(combined)) {
      console.log('[5/6] Sprite runs on Sprites 1 (native automations require Sprites 2).');
      console.log('      Daily 09:00 Europe/Madrid scheduling is handled by .github/workflows/sprite-daily.yml.');
      return 'github-actions';
    }
    throw new Error(`Could not inspect Sprite automations: ${combined.trim()}`);
  }

  // Preserve existing enabled/paused state unless --resume or --pause was explicitly requested.
  let existing = null;
  try {
    const parsed = JSON.parse(probe.stdout);
    const items = Array.isArray(parsed) ? parsed : (parsed.automations ?? []);
    existing = items.find((a) => a.name === AUTOMATION_NAME) ?? null;
  } catch {
    existing = null;
  }

  let shouldBePaused = true;
  if (resume) shouldBePaused = false;
  else if (pause) shouldBePaused = true;
  else if (existing && existing.enabled === true) shouldBePaused = false;

  // Timezone cannot be changed in place; only recreate if timezone actually differs.
  if (existing && existing.when?.timezone && existing.when.timezone !== timezone) {
    run('fly', ['sprites', 'automations', 'delete', '-s', sprite, ...orgFlags, AUTOMATION_NAME], { allowFail: false });
  }

  console.log(`[5/6] Configuring native Sprites 2 automation '${AUTOMATION_NAME}' (${cron} ${timezone}, ${shouldBePaused ? 'paused' : 'active'})...`);
  const args = [
    'sprites',
    'automations',
    'create',
    '-s',
    sprite,
    ...orgFlags,
    AUTOMATION_NAME,
    '--cron',
    cron,
    '--timezone',
    timezone,
    '--exec',
    '--after',
    'sleep_if_woken',
    '--timeout',
    '35m',
  ];
  if (shouldBePaused) args.push('--paused');
  args.push('--', 'bash', `${SPRITE_REPO_DIR}/sprite/daily-run.sh`);
  run('fly', args, { inherit: true });
  return 'sprites-v2';
}

function verifyZeroSecretsBeforeCheckpoint(sprite, org) {
  const orgFlags = org ? ['-o', org] : [];
  const checkScript = `
set -euo pipefail
cd "${SPRITE_REPO_DIR}"
if [ -d .secrets ] && [ -n "$(ls -A .secrets 2>/dev/null)" ]; then
  echo "ERROR: .secrets/ is non-empty on Sprite — refusing to create baseline checkpoint" >&2
  exit 1
fi
.venv/bin/python scripts/scan_secrets.py --fast
`;
  run('fly', ['sprites', 'exec', '-s', sprite, ...orgFlags, '--', 'bash', '-s'], {
    input: checkScript,
    inherit: true,
  });
}

function createBaselineCheckpoint(sprite, org) {
  const orgFlags = org ? ['-o', org] : [];
  console.log(`[6/6] Verifying zero secrets and creating baseline checkpoint for '${sprite}'...`);
  verifyZeroSecretsBeforeCheckpoint(sprite, org);
  run('fly', ['sprites', 'checkpoint', 'create', '-s', sprite, ...orgFlags, '--comment', 'verified zero-secret baseline'], {
    inherit: true,
  });
}

async function main() {
  const options = parseOptions(process.argv, 2, {
    flags: ['resume', 'pause', 'skip-bootstrap', 'skip-policy', 'allow-open-egress', 'skip-checkpoint'],
    values: ['sprite', 'org', 'repo', 'branch', 'cron', 'timezone', 'visibility', 'person-urn', 'expires-at'],
  });
  if (options.resume && options.pause) {
    throw new UsageError('Pass --resume or --pause, not both');
  }
  if (!options['skip-bootstrap'] && options['skip-policy'] && !options['allow-open-egress']) {
    throw new UsageError(
      'Bootstrap resets the egress policy; refusing --skip-policy without --allow-open-egress so the Sprite is never left unrestricted',
    );
  }

  const sprite = options.sprite || DEFAULT_SPRITE;
  const org = options.org || null;
  const repo = options.repo || DEFAULT_REPO;
  const branch = options.branch || 'main';
  validateRepoAndBranch(repo, branch);

  const cron = options.cron || '0 9 * * *';
  const timezone = options.timezone || 'Europe/Madrid';
  const visibility = options.visibility || 'PUBLIC';
  if (!['PUBLIC', 'CONNECTIONS'].includes(visibility)) {
    throw new UsageError(`--visibility must be PUBLIC or CONNECTIONS, got '${visibility}'`);
  }

  ensureSprite(sprite, org);

  let policyApplied = false;
  try {
    if (!options['skip-bootstrap']) {
      bootstrapSprite(sprite, repo, branch, org);
    } else {
      console.log('[2/6] Skipping bootstrap (--skip-bootstrap).');
    }

    console.log('[3/6] Syncing non-secret runtime metadata (.sprite-config.json)...');
    const personUrn = options['person-urn'] || detectGithubVar('LINKEDIN_PERSON_URN', repo);
    const tokenExpiresAt = options['expires-at'] || detectGithubVar('LINKEDIN_TOKEN_EXPIRES_AT', repo);
    const cfg = writeSpriteConfig(
      sprite,
      {
        repo,
        branch,
        visibility,
        ...(personUrn ? { personUrn } : {}),
        ...(tokenExpiresAt ? { tokenExpiresAt } : {}),
      },
      { org },
    );
    console.log(`      repo=${cfg.repo}@${cfg.branch} visibility=${cfg.visibility} personUrn=${cfg.personUrn || '(unset)'}`);
  } finally {
    if (!options['skip-policy']) {
      console.log(`[4/6] Applying host-enforced egress network policy (${path.relative(ROOT, POLICY_FILE)})...`);
      applyNetworkPolicy(sprite, org);
      policyApplied = true;
    } else {
      console.log('[4/6] Skipping network policy (--skip-policy).');
    }
  }

  if (!policyApplied && !options['skip-policy']) {
    throw new Error('Egress network policy was not applied');
  }

  const schedulerMode = configureAutomation(sprite, {
    org,
    cron,
    timezone,
    resume: Boolean(options.resume),
    pause: Boolean(options.pause),
  });

  if (!options['skip-checkpoint']) {
    createBaselineCheckpoint(sprite, org);
  } else {
    console.log('[6/6] Skipping checkpoint (--skip-checkpoint).');
  }

  console.log(`\nDONE: Fly Sprite '${sprite}' deployed (scheduler=${schedulerMode}).`);
  console.log('Next steps:');
  console.log('  1. Seed/rotate LinkedIn token:  npm run sprite:rotate -- --secret linkedin --stdin');
  console.log('  2. Seed/rotate GitHub PAT:      npm run sprite:rotate -- --secret github --stdin');
  console.log('  3. Seed/rotate Ollama Cloud:    npm run sprite:rotate -- --secret ollama --stdin');
  console.log('  4. (Optional) Gemini API key:   npm run sprite:rotate -- --secret gemini --stdin');
  if (schedulerMode === 'github-actions') {
    console.log('  5. Mint/rotate trigger token:   npm run sprite:rotate -- --secret trigger');
    console.log('  6. Smoke-test (dry-run):        npm run sprite:dry-run');
    console.log('  7. Enable daily schedule:       gh variable set SPRITE_AUTOPUBLISH --body true');
  } else {
    console.log('  5. Smoke-test (dry-run):        npm run sprite:dry-run');
    console.log(`  6. Enable daily schedule:       fly sprites automations resume -s ${sprite} ${AUTOMATION_NAME}`);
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
