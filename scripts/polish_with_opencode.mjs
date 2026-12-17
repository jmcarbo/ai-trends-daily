#!/usr/bin/env node
// Editorial polish harness powered by OpenCode + Ollama Cloud (deepseek-v4.1-flash:1214)
// routed through Fly Sprites' built-in `ollama` connector (zero API keys inside the VM).
//
// Pipeline:
//   1. Snapshots .runs/YYYY/MM/DD/edition.json and tracked git state.
//   2. Generates a temporary OpenCode v2 config pointing `ollama-gateway` at
//      OLLAMA_API_BASE/v1 (http://sprite.internal/v1/gateway/ollama/<id>/v1).
//   3. Invokes `opencode run --archived --auto` to polish copy in edition.json
//      against raw_signals.json following the M1-M6 rubric & character/word budgets.
//   4. Enforces strict structural/provenance/ASCII invariants and zero unexpected
//      repo edits, then re-renders via scripts/render.py --force and verifies all
//      14 gates (G1-G7 + L1-L7) via scripts/verify.py --variant both.
//   5. Automatically rolls back to the pre-polish verified baseline on any failure
//      (unless --strict is passed, which exits non-zero after rolling back).
//
// Usage:
//   OLLAMA_API_BASE=http://sprite.internal/v1/gateway/ollama/<id> \
//     node scripts/polish_with_opencode.mjs --date YYYY-MM-DD \
//       [--model deepseek-v4.1-flash:1214] [--timeout 180] [--strict]
import { execFileSync, spawnSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, realpathSync, rmSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { parseOptions, UsageError } from './lib/cli.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
export const DEFAULT_POLISH_MODEL = 'deepseek-v4.1-flash:1214';
const MODEL_RE = /^[A-Za-z0-9._:/-]+$/;

export function normalizeOllamaCloudModel(model = DEFAULT_POLISH_MODEL) {
  const trimmed = String(model ?? '').trim();
  if (!trimmed || !MODEL_RE.test(trimmed)) {
    throw new Error(`Invalid Ollama model identifier: ${model}`);
  }
  // Local Ollama daemons append `-cloud` to proxy to ollama.com; direct Ollama Cloud
  // endpoints (via Fly's `ollama` connector) use the bare tag (e.g. deepseek-v4.1-flash:1214).
  return trimmed.endsWith('-cloud') ? trimmed.slice(0, -'-cloud'.length) : trimmed;
}

export function resolveOllamaApiBase(override = process.env.OLLAMA_API_BASE) {
  const raw = (override ?? '').trim().replace(/\/+$/, '');
  if (!raw) throw new Error('OLLAMA_API_BASE is required (Fly Sprites ollama connector gateway URL)');
  let parsed;
  try {
    parsed = new URL(raw);
  } catch {
    throw new Error(`Invalid OLLAMA_API_BASE URL: ${raw}`);
  }
  if (parsed.username || parsed.password || parsed.search || parsed.hash) {
    throw new Error(`Refusing malformed OLLAMA_API_BASE: ${raw}`);
  }
  const host = parsed.hostname.toLowerCase();
  const isSpritesV2 = parsed.protocol === 'http:' && host === 'sprite.internal' && parsed.pathname.startsWith('/v1/gateway/');
  const isSpritesV1 = parsed.protocol === 'https:' && host === 'api.sprites.dev' && parsed.pathname.startsWith('/v1/gateway/');
  const isLoopback = parsed.protocol === 'http:' && (host === '127.0.0.1' || host === 'localhost');
  if (!isSpritesV2 && !isSpritesV1 && !isLoopback) {
    throw new Error(`Refusing insecure or non-gateway OLLAMA_API_BASE: ${raw}`);
  }
  return raw;
}

export function buildOpenCodeGatewayConfig(apiBase, model) {
  const normalizedModel = normalizeOllamaCloudModel(model);
  const baseURL = apiBase.endsWith('/v1') ? apiBase : `${apiBase}/v1`;
  return {
    $schema: 'https://opencode.ai/config.json',
    permission: 'allow',
    providers: {
      'ollama-gateway': {
        name: 'Ollama Cloud (Fly Sprites Gateway)',
        package: 'aisdk:@ai-sdk/openai-compatible',
        settings: {
          baseURL,
          apiKey: 'sprites-gw',
          headerTimeout: 180_000,
          chunkTimeout: 180_000,
        },
        models: {
          [normalizedModel]: {
            name: normalizedModel,
          },
        },
      },
    },
  };
}

function stableJson(val) {
  return JSON.stringify(val ?? null);
}

export function validatePolishedEdition(before, after) {
  const errors = [];
  if (!after || typeof after !== 'object' || Array.isArray(after)) {
    return ['Polished edition.json must be a JSON object'];
  }
  for (const key of ['edition_date', 'edition_number', 'source_health']) {
    if (stableJson(before[key]) !== stableJson(after[key])) {
      errors.push(`Immutable top-level field '${key}' was modified`);
    }
  }
  const bTrends = Array.isArray(before.trends) ? before.trends : [];
  const aTrends = Array.isArray(after.trends) ? after.trends : [];
  if (bTrends.length !== aTrends.length) {
    errors.push(`trends length changed (${bTrends.length} -> ${aTrends.length})`);
  } else {
    for (let i = 0; i < bTrends.length; i += 1) {
      const bt = bTrends[i];
      const at = aTrends[i];
      for (const field of ['id', 'rank', 'pillar', 'heat', 'velocity', 'delta', 'provenance']) {
        if (stableJson(bt[field]) !== stableJson(at?.[field])) {
          errors.push(`Trend #${bt.rank} immutable field '${field}' was modified`);
        }
      }
      for (const copyField of ['headline', 'why_it_matters', 'plain_headline', 'plain_summary', 'bubble_label', 'kicker']) {
        const val = at?.[copyField];
        if (typeof val === 'string' && /[^\x00-\x7f]/.test(val)) {
          errors.push(`Trend #${bt.rank} '${copyField}' contains non-ASCII characters`);
        }
      }
    }
  }

  const bRadar = Array.isArray(before.radar) ? before.radar : [];
  const aRadar = Array.isArray(after.radar) ? after.radar : [];
  if (bRadar.length !== aRadar.length) {
    errors.push(`radar length changed (${bRadar.length} -> ${aRadar.length})`);
  } else {
    for (let i = 0; i < bRadar.length; i += 1) {
      const br = bRadar[i];
      const ar = aRadar[i];
      for (const field of ['slot', 'url']) {
        if (stableJson(br[field]) !== stableJson(ar?.[field])) {
          errors.push(`Radar '${br.slot}' immutable field '${field}' was modified`);
        }
      }
      for (const copyField of ['title', 'note', 'plain_note']) {
        const val = ar?.[copyField];
        if (typeof val === 'string' && /[^\x00-\x7f]/.test(val)) {
          errors.push(`Radar '${br.slot}' '${copyField}' contains non-ASCII characters`);
        }
      }
    }
  }

  const tagline = after.masthead?.tagline;
  if (typeof tagline !== 'string' || !tagline.trim()) {
    errors.push('masthead.tagline is empty');
  } else if (/[^\x00-\x7f]/.test(tagline)) {
    errors.push('masthead.tagline contains non-ASCII characters');
  }

  return errors;
}

export function buildPolishPrompt(editionRelPath, rawSignalsRelPath) {
  return [
    `Polish the editorial copy in \`${editionRelPath}\` using ONLY factual evidence from \`${rawSignalsRelPath}\`.`,
    '',
    'Rules (strict):',
    '1. Edit ONLY `' + editionRelPath + '`. Do NOT touch any other file or run git/network commands.',
    '2. NEVER modify `edition_date`, `edition_number`, `source_health`, `provenance`, `cluster_ids`, source URLs, `id`, `rank`, `pillar`, `heat`, `velocity`, `delta`, or `radar[].slot` / `radar[].url`.',
    '3. Look up each trend cluster in `' + rawSignalsRelPath + '` by `provenance.cluster_ids[0]` and use only facts from `signals[].snippet`, `canonical_title`, signal titles, and URL path slugs. Never fabricate actors, motives, or numbers.',
    '4. Meaning rubric:',
    '   - M1 (News, not applause): `why_it_matters` and `plain_summary` explain who did what and why it matters today; never write "Drew 466 points and 431 comments".',
    '   - M2 (Actor + action): `headline`, `plain_headline`, and `bubble_label` name subject + verb (never bare entities or actorless shells).',
    '   - M3 (Metric quarantine): NO metric words (`points`, `comments`, `replies`, `likes`, `stars`, `upvotes`, `pts`, `cmt`) outside `key_metric`, `bubble_meta`, `radar.metric`, `big_figure`.',
    '   - M4 (Complete ASCII): complete thoughts, pure ASCII punctuation only (no em-dashes, no smart quotes, no emojis, no trailing prepositions).',
    '   - M5/M6 (Attribution & FT register): sentence case, present tense, attribute opinions to their source, no hype.',
    '5. Strict budgets:',
    '   - `masthead.tagline`: <=70c / <=11w, ends with `.`',
    '   - hero (#1): `kicker` <=24c/<=4w uppercase; `headline` <=54c/<=9w (no trailing `.`); `why_it_matters` <=78c/<=12w (ends `.`); `plain_headline` <=44c/<=8w (ends `.`); `plain_summary` <=96c/<=16w (ends `.`).',
    '   - ranks #2-#7: `headline` <=41c/<=7w; `why_it_matters` <=56c/<=9w; `plain_headline` <=52c/<=8w (complete sentence, ends `.`, max 2 lines); `plain_summary` <=72c/<=11w (complete sentence, ends `.`, max 2 lines); `bubble_label` <=19c/<=3w.',
    '   - radar: `note` <=52c/<=8w; figure `plain_note` <=42c/<=7w.',
    '   - Keep total desktop words well under 270 and LinkedIn editorial words under 185.',
    '',
    'Write valid formatted JSON back to `' + editionRelPath + '` and finish concisely.',
  ].join('\n');
}

function trackedGitStatus(root) {
  return execFileSync('git', ['status', '--porcelain=v1', '--untracked-files=no'], {
    cwd: root,
    encoding: 'utf8',
  });
}

function rollbackEdition(pyBin, editionPath, originalRaw, root) {
  writeFileSync(editionPath, originalRaw, 'utf8');
  execFileSync(pyBin, ['scripts/render.py', editionPath, '--force'], {
    cwd: root,
    stdio: 'inherit',
  });
}

async function main() {
  const options = parseOptions(process.argv, 2, {
    flags: ['strict'],
    values: ['date', 'model', 'timeout', 'python'],
  });
  const date = options.date;
  if (!date || !/^\d{4}-\d{2}-\d{2}$/.test(date)) {
    throw new UsageError('Pass --date YYYY-MM-DD');
  }
  const timeoutSec = options.timeout ? Number(options.timeout) : 180;
  if (!Number.isFinite(timeoutSec) || timeoutSec < 15 || timeoutSec > 900) {
    throw new UsageError('--timeout must be between 15 and 900 seconds');
  }

  const apiBase = resolveOllamaApiBase();
  const model = normalizeOllamaCloudModel(options.model || DEFAULT_POLISH_MODEL);
  const pyBin = options.python || path.join(ROOT, '.venv/bin/python');
  const [y, m, d] = date.split('-');
  const rdirRel = path.join('.runs', y, m, d);
  const edirRel = path.join('editions', y, m, d);
  const editionRel = path.join(rdirRel, 'edition.json');
  const rawSignalsRel = path.join(rdirRel, 'raw_signals.json');
  const editionAbs = path.join(ROOT, editionRel);
  const rawSignalsAbs = path.join(ROOT, rawSignalsRel);

  if (!existsSync(editionAbs) || !existsSync(rawSignalsAbs)) {
    throw new Error(`Missing run artifacts (${editionRel} or ${rawSignalsRel}); run generate_daily.py first`);
  }

  const originalRaw = readFileSync(editionAbs, 'utf8');
  const beforeObj = JSON.parse(originalRaw);
  const statusBefore = trackedGitStatus(ROOT);

  const tmpDir = mkdtempSync(path.join(os.tmpdir(), 'opencode-polish-'));
  const cfgDir = path.join(tmpDir, 'opencode');
  mkdirSync(cfgDir, { recursive: true, mode: 0o700 });
  const cfgPath = path.join(cfgDir, 'opencode.json');
  writeFileSync(cfgPath, JSON.stringify(buildOpenCodeGatewayConfig(apiBase, model), null, 2), { mode: 0o600 });

  const failOrRollback = (reason) => {
    console.warn(`WARN: OpenCode editorial polish failed (${reason}); rolling back to verified baseline.`);
    rollbackEdition(pyBin, editionAbs, originalRaw, ROOT);
    if (options.strict) {
      throw new Error(`Strict OpenCode polish failed: ${reason}`);
    }
  };

  try {
    console.log(`[polish] Running OpenCode editorial polish (model=ollama-gateway/${model})...`);
    const prompt = buildPolishPrompt(editionRel, rawSignalsRel);
    const oc = spawnSync(
      'opencode',
      ['run', '--standalone', '--archived', '--auto', '-m', `ollama-gateway/${model}`, prompt],
      {
        cwd: ROOT,
        encoding: 'utf8',
        timeout: timeoutSec * 1000,
        env: {
          ...process.env,
          XDG_CONFIG_HOME: tmpDir,
          OPENCODE_DISABLE_AUTOUPDATE: '1',
          // Never expose provider keys to the agent harness.
          LINKEDIN_ACCESS_TOKEN: '',
          GITHUB_TOKEN: '',
          GH_TOKEN: '',
          GEMINI_API_KEY: '',
          OLLAMA_API_KEY: '',
        },
      },
    );
    if (oc.error) {
      failOrRollback(`opencode exec error: ${oc.error.message}`);
      return;
    }
    if (oc.status !== 0) {
      const snippet = (oc.stderr || oc.stdout || '').trim().slice(0, 300);
      failOrRollback(`opencode exited ${oc.status}: ${snippet}`);
      return;
    }

    const statusAfter = trackedGitStatus(ROOT);
    if (statusAfter !== statusBefore) {
      // Restore any tracked files accidentally modified by the agent.
      spawnSync('git', ['checkout', '--', '.'], { cwd: ROOT, encoding: 'utf8' });
      failOrRollback('opencode modified tracked repository files outside .runs/');
      return;
    }

    let afterObj;
    try {
      afterObj = JSON.parse(readFileSync(editionAbs, 'utf8'));
    } catch (err) {
      failOrRollback(`polished edition.json is invalid JSON: ${err.message}`);
      return;
    }

    const invariantErrors = validatePolishedEdition(beforeObj, afterObj);
    if (invariantErrors.length > 0) {
      failOrRollback(`invariant violations: ${invariantErrors.join('; ')}`);
      return;
    }

    console.log('[polish] Re-rendering polished edition and verifying all 14 QA gates...');
    const renderRes = spawnSync(pyBin, ['scripts/render.py', editionAbs, '--force'], {
      cwd: ROOT,
      encoding: 'utf8',
    });
    if (renderRes.status !== 0) {
      failOrRollback(`render.py failed: ${(renderRes.stderr || renderRes.stdout).trim().slice(0, 240)}`);
      return;
    }

    const verifyRes = spawnSync(pyBin, ['scripts/verify.py', path.join(ROOT, edirRel), '--variant', 'both'], {
      cwd: ROOT,
      encoding: 'utf8',
    });
    const verifyOut = `${verifyRes.stdout ?? ''}\n${verifyRes.stderr ?? ''}`;
    const gatesOk =
      verifyRes.status === 0 &&
      verifyOut.includes('HARD GATES:') &&
      verifyOut.includes('LINKEDIN GATES:') &&
      verifyOut.includes('VERIFY: PASS');
    if (!gatesOk) {
      failOrRollback(`14-gate verify failed: ${verifyOut.trim().slice(-300)}`);
      return;
    }

    // Rebuild hierarchical READMEs so root/month/day READMEs match the polished edition.
    const readmeRes = spawnSync(pyBin, ['scripts/build_readmes.py'], { cwd: ROOT, encoding: 'utf8' });
    if (readmeRes.status !== 0) {
      failOrRollback(`build_readmes.py failed: ${(readmeRes.stderr || readmeRes.stdout).trim().slice(0, 200)}`);
      return;
    }

    console.log(`POLISH_OK: OpenCode (${model}) editorial polish verified (14/14 gates PASS)`);
  } finally {
    rmSync(tmpDir, { recursive: true, force: true });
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
