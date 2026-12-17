#!/usr/bin/env node
// Commits local repository changes to GitHub using the GitHub Git Data REST API.
//
// Designed for zero-secret Fly Sprites: routes all calls through GITHUB_API_BASE
// (the Sprites Connector gateway, which injects the GitHub credential at the edge)
// so no PAT or SSH key ever resides inside the Sprite VM. Also supports direct
// https://api.github.com with GITHUB_TOKEN for local testing.
//
// Usage:
//   node scripts/github_commit_api.mjs \
//     --repo jmcarbo/ai-trends-daily \
//     --branch main \
//     --message "archive: add verified daily edition 2026-12-18" \
//     --paths "README.md,editions/" [--dry-run]
import { execFileSync } from 'node:child_process';
import { lstatSync, readFileSync, readlinkSync, realpathSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseOptions, UsageError } from './lib/cli.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const DEFAULT_API = 'https://api.github.com';
const REQUEST_TIMEOUT_MS = 30_000;
const MAX_FILE_BYTES = 25 * 1024 * 1024; // 25 MiB safety cap per file
const MAX_CHANGED_FILES = 250;

export function resolveGithubApiBase(override = process.env.GITHUB_API_BASE) {
  const raw = (override ?? '').trim().replace(/\/+$/, '');
  if (!raw) return DEFAULT_API;
  let parsed;
  try {
    parsed = new URL(raw);
  } catch {
    throw new Error(`Invalid GITHUB_API_BASE URL: ${raw}`);
  }
  if (parsed.username || parsed.password || parsed.search || parsed.hash) {
    throw new Error(`Refusing malformed GITHUB_API_BASE: ${raw}`);
  }
  if (raw === DEFAULT_API) return DEFAULT_API;
  const host = parsed.hostname.toLowerCase();
  const isSpritesV1 = parsed.protocol === 'https:' && host === 'api.sprites.dev' && parsed.pathname.startsWith('/v1/gateway/');
  const isSpritesV2 = parsed.protocol === 'http:' && host === 'sprite.internal' && parsed.pathname.startsWith('/v1/gateway/');
  const isLoopback = parsed.protocol === 'http:' && (host === '127.0.0.1' || host === 'localhost');
  if (!isSpritesV1 && !isSpritesV2 && !isLoopback) {
    throw new Error(`Refusing insecure or non-gateway GITHUB_API_BASE: ${raw}`);
  }
  return raw;
}

export function validateRepoAndBranch(repo, branch) {
  const repoParts = String(repo ?? '').split('/');
  if (
    repoParts.length !== 2 ||
    repoParts.some((seg) => !seg || seg === '.' || seg === '..' || !/^[A-Za-z0-9_.-]+$/.test(seg))
  ) {
    throw new Error(`Invalid --repo value: ${repo}`);
  }
  const branchStr = String(branch ?? '');
  if (!branchStr || branchStr.startsWith('/') || branchStr.endsWith('/') || branchStr.includes('//')) {
    throw new Error(`Invalid --branch value: ${branch}`);
  }
  const branchParts = branchStr.split('/');
  if (branchParts.some((seg) => !seg || seg === '.' || seg === '..' || !/^[A-Za-z0-9_.-]+$/.test(seg))) {
    throw new Error(`Invalid --branch value: ${branch}`);
  }
  return {
    owner: repoParts[0],
    name: repoParts[1],
    encodedBranch: branchParts.map(encodeURIComponent).join('/'),
  };
}

export function parsePorcelainStatus(raw) {
  const tokens = raw.split('\0').filter(Boolean);
  const changes = [];
  for (let i = 0; i < tokens.length; i += 1) {
    const entry = tokens[i];
    const xy = entry.slice(0, 2);
    const filePath = entry.slice(3);
    if (!filePath) continue;
    const isRename = xy[0] === 'R' || xy[1] === 'R';
    const isCopy = xy[0] === 'C' || xy[1] === 'C';
    if (isRename || isCopy) {
      const oldPath = tokens[i + 1];
      i += 1;
      // Only renames delete the source path; copies keep the source intact.
      if (isRename && oldPath) changes.push({ path: oldPath, deleted: true });
      changes.push({ path: filePath, deleted: false });
      continue;
    }
    const deleted = xy[0] === 'D' || xy[1] === 'D';
    changes.push({ path: filePath, deleted });
  }
  const byPath = new Map();
  for (const item of changes) byPath.set(item.path, item);
  return [...byPath.values()].sort((a, b) => a.path.localeCompare(b.path));
}

export function collectChangedFiles(paths, root = ROOT) {
  const raw = execFileSync(
    'git',
    ['status', '--porcelain=v1', '-uall', '-z', '--', ...paths],
    { cwd: root, encoding: 'utf8' },
  );
  return parsePorcelainStatus(raw);
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function ghRequest(apiBase, token, apiPath, { method = 'GET', body = null, retryTransient = true } = {}) {
  const headers = {
    Accept: 'application/vnd.github+json',
    'X-GitHub-Api-Version': '2022-11-28',
    'User-Agent': 'ai-trends-daily-sprite/1.0',
    ...(token ? { Authorization: `Bearer ${token}` } : {}),
    ...(body !== null ? { 'Content-Type': 'application/json' } : {}),
  };
  const maxTries = retryTransient ? 3 : 1;
  let lastError = null;
  for (let attempt = 1; attempt <= maxTries; attempt += 1) {
    try {
      const res = await fetch(`${apiBase}${apiPath}`, {
        method,
        headers,
        redirect: 'manual',
        ...(body !== null ? { body: JSON.stringify(body) } : {}),
        signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
      });
      const text = await res.text();
      let json = null;
      try {
        json = text ? JSON.parse(text) : null;
      } catch {
        json = null;
      }
      if (!res.ok) {
        const err = new Error(`GitHub API ${method} ${apiPath} failed (${res.status}): ${text.slice(0, 300)}`);
        err.status = res.status;
        err.body = json ?? text;
        if (retryTransient && (res.status === 429 || res.status >= 500) && attempt < maxTries) {
          const retryAfter = Number(res.headers.get('retry-after'));
          const delayMs = Number.isFinite(retryAfter) && retryAfter > 0
            ? Math.min(retryAfter * 1000, 15_000)
            : 500 * attempt;
          await sleep(delayMs);
          lastError = err;
          continue;
        }
        throw err;
      }
      return json;
    } catch (err) {
      lastError = err;
      if (retryTransient && !err.status && attempt < maxTries) {
        await sleep(500 * attempt);
        continue;
      }
      throw err;
    }
  }
  throw lastError;
}

function assertSafeRepoPath(relPath, realRoot) {
  if (!relPath || path.isAbsolute(relPath)) {
    throw new Error(`Refusing absolute or empty path: ${relPath}`);
  }
  const segments = relPath.split(/[\\/]/);
  if (segments.some((s) => s === '..' || s === '.')) {
    throw new Error(`Refusing path traversal segment in ${relPath}`);
  }
  const abs = path.resolve(realRoot, relPath);
  if (abs !== realRoot && !abs.startsWith(realRoot + path.sep)) {
    throw new Error(`Refusing path outside repository root: ${relPath}`);
  }
  return abs;
}

export async function commitFilesViaApi({
  repo,
  branch = 'main',
  message,
  changes,
  apiBase = resolveGithubApiBase(),
  token = process.env.GITHUB_TOKEN || process.env.GH_TOKEN || null,
  authorName = process.env.GIT_AUTHOR_NAME || 'ai-trends-daily-sprite[bot]',
  authorEmail = process.env.GIT_AUTHOR_EMAIL || 'ai-trends-daily-sprite@users.noreply.github.com',
  root = ROOT,
  maxAttempts = 3,
}) {
  const { owner, name, encodedBranch } = validateRepoAndBranch(repo, branch);
  if (!message || !message.trim()) {
    throw new Error('Commit --message is required');
  }
  if (changes.length > MAX_CHANGED_FILES) {
    throw new Error(`Refusing oversized commit (${changes.length} files > limit ${MAX_CHANGED_FILES})`);
  }
  const isGateway = apiBase !== DEFAULT_API;
  if (isGateway && token) {
    const parsed = new URL(apiBase);
    const isLoopback = parsed.hostname === '127.0.0.1' || parsed.hostname === 'localhost';
    if (!isLoopback) {
      throw new Error('Refusing to send GITHUB_TOKEN when GITHUB_API_BASE connector gateway is set');
    }
  }
  if (!isGateway && !token) {
    throw new Error('Set GITHUB_API_BASE (Sprites connector gateway) or GITHUB_TOKEN');
  }
  const effectiveToken = isGateway ? null : token;

  const realRoot = realpathSync(root);
  const prepared = [];
  for (const change of changes) {
    const abs = assertSafeRepoPath(change.path, realRoot);
    if (change.deleted) {
      prepared.push({ path: change.path, deleted: true, mode: '100644' });
      continue;
    }
    const stat = lstatSync(abs);
    if (stat.isSymbolicLink()) {
      const target = readlinkSync(abs);
      prepared.push({
        path: change.path,
        deleted: false,
        mode: '120000',
        contentBase64: Buffer.from(target, 'utf8').toString('base64'),
      });
      continue;
    }
    if (!stat.isFile()) {
      throw new Error(`Refusing non-regular file: ${change.path}`);
    }
    const realParent = realpathSync(path.dirname(abs));
    if (realParent !== realRoot && !realParent.startsWith(realRoot + path.sep)) {
      throw new Error(`Refusing symlinked directory escape for ${change.path}`);
    }
    if (stat.size > MAX_FILE_BYTES) {
      throw new Error(`File exceeds ${MAX_FILE_BYTES} byte limit: ${change.path} (${stat.size} bytes)`);
    }
    const mode = (stat.mode & 0o111) !== 0 ? '100755' : '100644';
    prepared.push({
      path: change.path,
      deleted: false,
      mode,
      contentBase64: readFileSync(abs).toString('base64'),
    });
  }

  // Upload content-addressed blobs once.
  const treeEntries = [];
  for (const item of prepared) {
    if (item.deleted) {
      treeEntries.push({
        path: item.path,
        mode: item.mode,
        type: 'blob',
        sha: null,
      });
      continue;
    }
    const blob = await ghRequest(apiBase, effectiveToken, `/repos/${owner}/${name}/git/blobs`, {
      method: 'POST',
      body: { content: item.contentBase64, encoding: 'base64' },
    });
    if (!blob?.sha) throw new Error(`GitHub did not return blob sha for ${item.path}`);
    treeEntries.push({
      path: item.path,
      mode: item.mode,
      type: 'blob',
      sha: blob.sha,
    });
  }

  const changedPathSet = new Set(prepared.map((p) => p.path));
  let initialParentSha = null;
  let lastError = null;

  for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
    const ref = await ghRequest(apiBase, effectiveToken, `/repos/${owner}/${name}/git/ref/heads/${encodedBranch}`);
    const parentSha = ref?.object?.sha;
    if (!parentSha) throw new Error(`Could not resolve heads/${branch} SHA`);

    if (!initialParentSha) {
      initialParentSha = parentSha;
    } else if (parentSha !== initialParentSha) {
      // Check whether the concurrent commit touched any of our target paths before replaying.
      const cmp = await ghRequest(
        apiBase,
        effectiveToken,
        `/repos/${owner}/${name}/compare/${initialParentSha}...${parentSha}`,
      );
      const conflict = (cmp?.files ?? []).find((f) => changedPathSet.has(f.filename));
      if (conflict) {
        throw new Error(
          `Refusing to overwrite concurrent remote change to ${conflict.filename} between ${initialParentSha.slice(0, 7)} and ${parentSha.slice(0, 7)}`,
        );
      }
      initialParentSha = parentSha;
    }

    const parentCommit = await ghRequest(apiBase, effectiveToken, `/repos/${owner}/${name}/git/commits/${parentSha}`);
    const baseTreeSha = parentCommit?.tree?.sha;
    if (!baseTreeSha) throw new Error(`Could not resolve base tree SHA for ${parentSha}`);

    const newTree = await ghRequest(apiBase, effectiveToken, `/repos/${owner}/${name}/git/trees`, {
      method: 'POST',
      body: { base_tree: baseTreeSha, tree: treeEntries },
    });

    const newCommit = await ghRequest(apiBase, effectiveToken, `/repos/${owner}/${name}/git/commits`, {
      method: 'POST',
      body: {
        message,
        tree: newTree.sha,
        parents: [parentSha],
        author: { name: authorName, email: authorEmail, date: new Date().toISOString() },
      },
    });

    try {
      await ghRequest(apiBase, effectiveToken, `/repos/${owner}/${name}/git/refs/heads/${encodedBranch}`, {
        method: 'PATCH',
        body: { sha: newCommit.sha, force: false },
        retryTransient: false,
      });
      return { sha: newCommit.sha, files: changes.length };
    } catch (err) {
      lastError = err;
      const msg = String(err.message || '');
      const isNonFastForward = err.status === 409 || (err.status === 422 && /fast forward|reference|update/i.test(msg));
      if (isNonFastForward && attempt < maxAttempts) {
        await sleep(300 * attempt);
        continue;
      }
      throw err;
    }
  }
  throw lastError ?? new Error('Failed to update branch ref after retries');
}

async function main() {
  const options = parseOptions(process.argv, 2, {
    flags: ['dry-run'],
    values: ['repo', 'branch', 'message', 'paths'],
  });
  const repo = options.repo || process.env.GITHUB_REPO || 'jmcarbo/ai-trends-daily';
  const branch = options.branch || process.env.GITHUB_BRANCH || 'main';
  const message = options.message;
  const paths = (options.paths || 'README.md,editions/')
    .split(',')
    .map((p) => p.trim())
    .filter(Boolean);

  if (!message) throw new UsageError('Pass --message "commit message"');
  const changes = collectChangedFiles(paths);
  if (changes.length === 0) {
    console.log('NO_CHANGES');
    return;
  }

  if (options['dry-run']) {
    console.log(`DRY RUN: would commit ${changes.length} file(s) to ${repo}@${branch}:`);
    for (const c of changes) {
      console.log(`  ${c.deleted ? 'D' : 'M'} ${c.path}`);
    }
    return;
  }

  const result = await commitFilesViaApi({ repo, branch, message, changes });
  console.log(`COMMITTED ${result.sha} (${result.files} files)`);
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
