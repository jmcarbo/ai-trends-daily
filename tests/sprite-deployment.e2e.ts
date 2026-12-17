import { describe, test, expect } from 'e2e';
import { chmodSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import http from 'node:http';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parseOptions } from '../scripts/lib/cli.mjs';
import { resolveApiBase, resolveUploadUrl } from '../scripts/linkedin_publish.mjs';
import {
  commitFilesViaApi,
  parsePorcelainStatus,
  resolveGithubApiBase,
  validateRepoAndBranch,
} from '../scripts/github_commit_api.mjs';
import {
  buildAccessPolicy,
  findConnectionsForSecret,
  gatewayUrlForConnection,
  isPolicyCompliant,
  parseApiJson,
  redactText,
  SPRITE_LABELS,
} from '../scripts/sprite_secrets.mjs';
import {
  buildOpenCodeGatewayConfig,
  normalizeOllamaCloudModel,
  resolveOllamaApiBase,
  validatePolishedEdition,
} from '../scripts/polish_with_opencode.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));

describe('Fly Sprite zero-secret deployment contract', () => {
  test('accepts Sprites 1 and Sprites 2 connector gateway URLs for LinkedIn API base', () => {
    const v1 = resolveApiBase('https://api.sprites.dev/v1/gateway/custom_api/conn_123/');
    const v2 = resolveApiBase('http://sprite.internal/v1/gateway/custom_api/conn_123/');
    expect(v1).toBe('https://api.sprites.dev/v1/gateway/custom_api/conn_123');
    expect(v2).toBe('http://sprite.internal/v1/gateway/custom_api/conn_123');
  });

  test('rejects arbitrary external HTTPS hosts and plaintext hosts for LinkedIn API base', () => {
    let httpsErr: unknown;
    let httpErr: unknown;
    try {
      resolveApiBase('https://attacker.example/v1/gateway/custom_api/id');
    } catch (caught) {
      httpsErr = caught;
    }
    try {
      resolveApiBase('http://api.linkedin.com');
    } catch (caught) {
      httpErr = caught;
    }
    expect(httpsErr).toBeDefined();
    expect(httpErr).toBeDefined();
  });

  test('rewrites api.linkedin.com uploadUrl onto gateway and routes www.linkedin.com only with explicit upload gateway', () => {
    const gateway = 'https://api.sprites.dev/v1/gateway/custom_api/conn_li';
    const uploadGw = 'https://api.sprites.dev/v1/gateway/custom_api/conn_li_up';
    const apiUpload = resolveUploadUrl('https://api.linkedin.com/dmsUpload/sp/abc/0?v=beta', gateway);
    const wwwUpload = resolveUploadUrl('https://www.linkedin.com/dms-uploads/sp/abc/0?v=beta', gateway, uploadGw);
    let missingUploadGwErr: unknown;
    try {
      resolveUploadUrl('https://www.linkedin.com/dms-uploads/sp/abc/0?v=beta', gateway, '');
    } catch (caught) {
      missingUploadGwErr = caught;
    }
    expect(apiUpload).toBe(`${gateway}/dmsUpload/sp/abc/0?v=beta`);
    expect(wwwUpload).toBe(`${uploadGw}/dms-uploads/sp/abc/0?v=beta`);
    expect(missingUploadGwErr).toBeDefined();
    expect(String((missingUploadGwErr as Error)?.message)).toContain('LINKEDIN_UPLOAD_API_BASE');
  });

  test('rejects image uploadUrl on an unexpected origin in both direct and connector modes', () => {
    let directErr: unknown;
    let connectorErr: unknown;
    try {
      resolveUploadUrl('https://evil.example/upload', 'https://api.linkedin.com');
    } catch (caught) {
      directErr = caught;
    }
    try {
      resolveUploadUrl('https://evil.example/upload', 'http://sprite.internal/v1/gateway/custom_api/conn_123');
    } catch (caught) {
      connectorErr = caught;
    }
    expect(directErr).toBeDefined();
    expect(connectorErr).toBeDefined();
  });

  test('rejects non-gateway external hosts and traversal repo/branch names in GitHub commit helper', () => {
    let baseErr: unknown;
    let repoErr: unknown;
    let branchErr: unknown;
    try {
      resolveGithubApiBase('https://attacker.example/api');
    } catch (caught) {
      baseErr = caught;
    }
    try {
      validateRepoAndBranch('../evil', 'main');
    } catch (caught) {
      repoErr = caught;
    }
    try {
      validateRepoAndBranch('jmcarbo/ai-trends-daily', 'feature/../main');
    } catch (caught) {
      branchErr = caught;
    }
    expect(baseErr).toBeDefined();
    expect(repoErr).toBeDefined();
    expect(branchErr).toBeDefined();
  });

  test('distinguishes git copies from renames in porcelain status without deleting copy sources', () => {
    const raw = 'C  dest.txt\0src.txt\0R  new.txt\0old.txt\0 M README.md\0';
    const changes = parsePorcelainStatus(raw);
    expect(changes).toEqual([
      { path: 'dest.txt', deleted: false },
      { path: 'new.txt', deleted: false },
      { path: 'old.txt', deleted: true },
      { path: 'README.md', deleted: false },
    ]);
  });

  test('commits executable files through GitHub REST gateway without Authorization header', async () => {
    const tmpDir = mkdtempSync(path.join(os.tmpdir(), 'sprite-gh-test-'));
    const seen: Array<{ method: string; url: string; auth: string | undefined }> = [];
    let sentTree: Array<{ path: string; mode: string }> = [];
    const server = http.createServer((req, res) => {
      seen.push({ method: req.method ?? '', url: req.url ?? '', auth: req.headers.authorization });
      let raw = '';
      req.on('data', (chunk) => {
        raw += chunk;
      });
      req.on('end', () => {
        res.setHeader('Content-Type', 'application/json');
        if (req.method === 'POST' && req.url?.endsWith('/git/blobs')) {
          res.end(JSON.stringify({ sha: 'blob_sha_1' }));
          return;
        }
        if (req.method === 'GET' && req.url?.endsWith('/git/ref/heads/main')) {
          res.end(JSON.stringify({ object: { sha: 'parent_sha_1' } }));
          return;
        }
        if (req.method === 'GET' && req.url?.endsWith('/git/commits/parent_sha_1')) {
          res.end(JSON.stringify({ tree: { sha: 'base_tree_1' } }));
          return;
        }
        if (req.method === 'POST' && req.url?.endsWith('/git/trees')) {
          sentTree = JSON.parse(raw).tree;
          res.end(JSON.stringify({ sha: 'new_tree_1' }));
          return;
        }
        if (req.method === 'POST' && req.url?.endsWith('/git/commits')) {
          res.end(JSON.stringify({ sha: 'new_commit_1' }));
          return;
        }
        if (req.method === 'PATCH' && req.url?.endsWith('/git/refs/heads/main')) {
          res.end(JSON.stringify({ object: { sha: 'new_commit_1' } }));
          return;
        }
        res.statusCode = 404;
        res.end(JSON.stringify({ error: `unexpected ${req.method} ${req.url}` }));
      });
    });

    let result: { sha: string; files: number } | null = null;
    try {
      await new Promise<void>((resolve) => server.listen(0, '127.0.0.1', () => resolve()));
      const addr = server.address();
      const port = typeof addr === 'object' && addr ? addr.port : 0;
      const execFile = path.join(tmpDir, 'run.sh');
      writeFileSync(execFile, '#!/bin/sh\necho ok\n', 'utf8');
      chmodSync(execFile, 0o755);

      result = await commitFilesViaApi({
        repo: 'jmcarbo/ai-trends-daily',
        branch: 'main',
        message: 'test: connector commit',
        changes: [{ path: 'run.sh', deleted: false }],
        apiBase: `http://127.0.0.1:${port}`,
        token: null,
        root: tmpDir,
      });
    } finally {
      await new Promise<void>((resolve) => server.close(() => resolve()));
      rmSync(tmpDir, { recursive: true, force: true });
    }

    expect(result).toEqual({ sha: 'new_commit_1', files: 1 });
    expect(sentTree[0]?.mode).toBe('100755');
    expect(seen).toHaveLength(6);
    expect(seen.every((entry) => entry.auth === undefined)).toBe(true);
  });

  test('blocks symlinked directory escape when uploading files via GitHub API', async () => {
    const tmpDir = mkdtempSync(path.join(os.tmpdir(), 'sprite-symlink-repo-'));
    const outsideDir = mkdtempSync(path.join(os.tmpdir(), 'sprite-symlink-out-'));
    let error: unknown;
    try {
      writeFileSync(path.join(outsideDir, 'secret.txt'), 'outside-secret', 'utf8');
      mkdirSync(path.join(tmpDir, 'editions'), { recursive: true });
      symlinkSync(outsideDir, path.join(tmpDir, 'editions', 'escape'));

      await commitFilesViaApi({
        repo: 'jmcarbo/ai-trends-daily',
        branch: 'main',
        message: 'test: symlink escape',
        changes: [{ path: 'editions/escape/secret.txt', deleted: false }],
        apiBase: 'http://127.0.0.1:1',
        token: null,
        root: tmpDir,
      });
    } catch (caught) {
      error = caught;
    } finally {
      rmSync(tmpDir, { recursive: true, force: true });
      rmSync(outsideDir, { recursive: true, force: true });
    }
    expect(error).toBeDefined();
    expect(String((error as Error)?.message)).toContain('symlinked directory escape');
  });

  test('rejects duplicate CLI options instead of silently overriding', () => {
    let error: unknown;
    try {
      parseOptions(['node', 'script.mjs', '--secret', 'linkedin', '--secret', 'github'], 2, {
        flags: [],
        values: ['secret'],
      });
    } catch (caught) {
      error = caught;
    }
    expect(error).toBeDefined();
    expect(String((error as Error)?.message)).toContain('duplicate option --secret');
  });

  test('verifies deny-by-default connector policy compliance and secret redaction', () => {
    const good = buildAccessPolicy();
    const badAllowAll = { allow_all: true, sprite_labels: SPRITE_LABELS };
    const badLabels = { allow_all: false, sprite_labels: ['app:ai-trends-daily'] };
    const redacted = redactText('error echoing super-secret-token-123456', ['super-secret-token-123456']);

    expect(isPolicyCompliant(good)).toBe(true);
    expect(isPolicyCompliant(badAllowAll)).toBe(false);
    expect(isPolicyCompliant(badLabels)).toBe(false);
    expect(redacted).toBe('error echoing <redacted>');
  });

  test('extracts JSON payload cleanly from fly sprites api CLI output', () => {
    const raw = [
      'URL: https://api.sprites.dev/v1/oauth/connections',
      '',
      '{"connections":[{"id":"conn_1","provider":"custom_api","provider_account_name":"linkedin-api"}]}',
      'The Sprites API answered with HTTP 200',
    ].join('\n');
    const parsed = parseApiJson(raw);
    const matches = findConnectionsForSecret(parsed.connections, 'linkedin');
    expect(matches).toHaveLength(1);
    expect(gatewayUrlForConnection(matches[0])).toBe('https://api.sprites.dev/v1/gateway/custom_api/conn_1');
  });

  test('network policy allowlists every feed domain, redirects, GitHub hosts, Pages, and Sprites gateway without wildcards', () => {
    const cfg = JSON.parse(readFileSync(path.join(ROOT, 'config.json'), 'utf8'));
    const policy = JSON.parse(readFileSync(path.join(ROOT, 'sprite/network-policy.json'), 'utf8'));
    const allowed = new Set(
      (policy.rules ?? [])
        .filter((r: { action?: string; domain?: string }) => r.action === 'allow' && r.domain)
        .map((r: { domain: string }) => r.domain),
    );
    const requiredExtra = [
      'api.sprites.dev',
      'github.com',
      'api.github.com',
      'objects.githubusercontent.com',
      'raw.githubusercontent.com',
      'codeload.github.com',
      'jmcarbo.github.io',
      'latent.space',
    ];
    const missing: string[] = [];
    for (const src of Object.values(cfg.sources ?? {}) as Array<{ url?: string; fallback_url?: string }>) {
      for (const u of [src.url, src.fallback_url]) {
        if (!u) continue;
        const host = new URL(u).hostname;
        if (!allowed.has(host)) missing.push(host);
      }
    }
    for (const host of requiredExtra) {
      if (!allowed.has(host)) missing.push(host);
    }
    const wildcards = [...allowed].filter((d) => String(d).includes('*'));

    expect(missing).toEqual([]);
    expect(wildcards).toEqual([]);
  });

  test('normalizes Ollama Cloud model tags and builds zero-secret OpenCode gateway config', () => {
    const model = normalizeOllamaCloudModel('deepseek-v4.1-flash:1214-cloud');
    const base = resolveOllamaApiBase('http://sprite.internal/v1/gateway/ollama/conn_ol/');
    const cfg = buildOpenCodeGatewayConfig(base, 'deepseek-v4.1-flash:1214-cloud');
    let badBaseErr: unknown;
    try {
      resolveOllamaApiBase('https://ollama.com');
    } catch (caught) {
      badBaseErr = caught;
    }
    expect(model).toBe('deepseek-v4.1-flash:1214');
    expect(cfg.providers['ollama-gateway'].settings.baseURL).toBe(
      'http://sprite.internal/v1/gateway/ollama/conn_ol/v1',
    );
    expect(cfg.providers['ollama-gateway'].models['deepseek-v4.1-flash:1214']).toBeDefined();
    expect(badBaseErr).toBeDefined();
  });

  test('validates OpenCode polished edition invariants and rejects provenance tampering or non-ASCII', () => {
    const before = {
      edition_date: '2026-12-17',
      edition_number: 47,
      source_health: { ok: 21 },
      masthead: { tagline: 'Clean baseline tagline.' },
      trends: [
        {
          id: 't1',
          rank: 1,
          pillar: 'models',
          heat: 90,
          velocity: 10,
          delta: 5,
          provenance: { cluster_ids: ['c1'] },
          headline: 'Baseline headline',
          why_it_matters: 'Baseline summary.',
        },
      ],
      radar: [{ slot: 'repo', url: 'https://github.com/org/repo', title: 'Repo', note: 'Clean note.' }],
    };
    const validAfter = structuredClone(before);
    validAfter.trends[0].headline = 'OpenAI ships new reasoning model';
    validAfter.trends[0].why_it_matters = 'OpenAI cuts inference cost for enterprise reasoning workloads.';

    const tamperedAfter = structuredClone(before);
    tamperedAfter.trends[0].provenance = { cluster_ids: ['c999'] };
    tamperedAfter.trends[0].headline = 'Bad em-dash — headline';

    expect(validatePolishedEdition(before, validAfter)).toEqual([]);
    const errs = validatePolishedEdition(before, tamperedAfter);
    expect(errs.some((e: string) => e.includes("immutable field 'provenance'"))).toBe(true);
    expect(errs.some((e: string) => e.includes('non-ASCII'))).toBe(true);
  });
});
