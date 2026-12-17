// Publishes an edition (text + 2160x2700 PNG) to LinkedIn via the official API.
//
//   node scripts/linkedin_publish.mjs text --text "hello" --visibility CONNECTIONS
//   node scripts/linkedin_publish.mjs publish --date 2026-12-04
//   node scripts/linkedin_publish.mjs delete --urn "urn:li:share:..."
//
// Credentials: .secrets/linkedin-token.json (from scripts/linkedin_oauth.mjs)
// or LINKEDIN_ACCESS_TOKEN plus LINKEDIN_PERSON_URN in the environment.
import { readFile } from 'node:fs/promises';
import {
  existsSync,
  readFileSync,
  readdirSync,
  realpathSync,
  renameSync,
  unlinkSync,
  writeFileSync,
} from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';
import { parseCommand, UsageError } from './lib/cli.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const DEFAULT_API = 'https://api.linkedin.com';
const VERSION = '202611';
const VISIBILITIES = new Set(['PUBLIC', 'CONNECTIONS']);
const COMMENT_MARKER = /^---\s*FIRST COMMENT.*---\s*$/m;
const MAX_COMMENTARY = 3000;
const MAX_COMMENT = 1250;
const DEFAULT_PAGES_BASE_URL = 'https://jmcarbo.github.io/ai-trends-daily';
const REQUEST_TIMEOUT_MS = 30_000;
const TOKEN_FILE = path.isAbsolute(process.env.LINKEDIN_TOKEN_FILE ?? '')
  ? process.env.LINKEDIN_TOKEN_FILE
  : path.join(ROOT, process.env.LINKEDIN_TOKEN_FILE ?? '.secrets/linkedin-token.json');

function fetchWithTimeout(url, options) {
  return fetch(url, {
    ...options,
    redirect: 'manual',
    signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
  });
}

export function resolveApiBase(override = process.env.LINKEDIN_API_BASE) {
  const raw = (override ?? '').trim().replace(/\/+$/, '');
  if (!raw) return DEFAULT_API;
  let parsed;
  try {
    parsed = new URL(raw);
  } catch {
    throw new Error(`Invalid LINKEDIN_API_BASE URL: ${raw}`);
  }
  if (parsed.username || parsed.password || parsed.search || parsed.hash) {
    throw new Error(`Refusing malformed LINKEDIN_API_BASE: ${raw}`);
  }
  if (raw === DEFAULT_API) return DEFAULT_API;
  const host = parsed.hostname.toLowerCase();
  const isSpritesV1 = parsed.protocol === 'https:' && host === 'api.sprites.dev' && parsed.pathname.startsWith('/v1/gateway/');
  const isSpritesV2 = parsed.protocol === 'http:' && host === 'sprite.internal' && parsed.pathname.startsWith('/v1/gateway/');
  const isLoopback = parsed.protocol === 'http:' && (host === '127.0.0.1' || host === 'localhost');
  if (!isSpritesV1 && !isSpritesV2 && !isLoopback) {
    throw new Error(`Refusing insecure or non-gateway LINKEDIN_API_BASE: ${raw}`);
  }
  return raw;
}

const LINKEDIN_UPLOAD_ORIGINS = new Set(['https://api.linkedin.com', 'https://www.linkedin.com']);

export function resolveUploadUrl(
  uploadUrl,
  apiBase = resolveApiBase(),
  uploadApiBase = process.env.LINKEDIN_UPLOAD_API_BASE,
) {
  let parsed;
  try {
    parsed = new URL(uploadUrl);
  } catch {
    throw new Error(`Invalid LinkedIn uploadUrl: ${uploadUrl}`);
  }
  if (parsed.protocol !== 'https:' || parsed.username || parsed.password || parsed.port) {
    throw new Error(`Refusing unsafe LinkedIn uploadUrl: ${parsed.origin}`);
  }
  if (!LINKEDIN_UPLOAD_ORIGINS.has(parsed.origin)) {
    throw new Error(`Refusing LinkedIn uploadUrl on unexpected origin ${parsed.origin}`);
  }
  if (apiBase === DEFAULT_API) return uploadUrl;
  if (parsed.origin === DEFAULT_API) {
    return `${apiBase}${parsed.pathname}${parsed.search}`;
  }
  // LinkedIn's Images API can return a signed upload URL on https://www.linkedin.com/dms-uploads/...
  if (uploadApiBase && uploadApiBase.trim()) {
    const resolvedUploadBase = resolveApiBase(uploadApiBase);
    return `${resolvedUploadBase}${parsed.pathname}${parsed.search}`;
  }
  throw new Error(
    `Cannot proxy uploadUrl on ${parsed.origin} through the api.linkedin.com connector gateway; ` +
      'configure LINKEDIN_UPLOAD_API_BASE for https://www.linkedin.com if LinkedIn returns www.linkedin.com upload URLs',
  );
}

export function detectPagesBaseUrl(root = ROOT) {
  const cfgPath = path.join(root, 'config.json');
  if (existsSync(cfgPath)) {
    try {
      const cfg = JSON.parse(readFileSync(cfgPath, 'utf8'));
      const raw = typeof cfg?.pages_base_url === 'string' ? cfg.pages_base_url.trim().replace(/\/+$/, '') : '';
      if (raw) return raw;
    } catch {
      // Fall back to default Pages URL if config.json cannot be parsed.
    }
  }
  return DEFAULT_PAGES_BASE_URL;
}

export function buildBriefingCommentary(date, { pagesBaseUrl = detectPagesBaseUrl() } = {}) {
  const [y, m, d] = date.split('-');
  const pagesUrl = `${pagesBaseUrl.replace(/\/+$/, '')}/editions/${y}/${m}/${d}/`;
  return `Full briefing & broadsheet: ${pagesUrl}`;
}

// LinkedIn's /rest/posts commentary field uses Little Text Format, where
// \ | { } @ [ ] ( ) < > # * _ ~ are markup tokens. Unescaped parentheses or
// brackets silently truncate the post. Escape every reserved character while
// preserving real #Hashtags (letter-leading) so hashtags stay clickable.
export function escapeLittleText(text) {
  return String(text ?? '')
    .replace(/([\\|{}@[\]()<>*_~])/g, '\\$1')
    .replace(/(^|[^A-Za-z0-9_])#(?!([A-Za-z][A-Za-z0-9_]*))/g, '$1\\#');
}

export function parseCaption(raw) {
  const match = raw.match(COMMENT_MARKER);
  if (!match) return { commentary: raw.trim(), firstComment: '' };
  return {
    commentary: raw.slice(0, match.index).trim(),
    firstComment: raw.slice(match.index + match[0].length).trim(),
  };
}

export function truncateComment(text) {
  if (text.length <= MAX_COMMENT) return text;
  const cut = text.slice(0, MAX_COMMENT - 1);
  const line = cut.lastIndexOf('\n');
  return `${(line > 0 ? cut.slice(0, line) : cut).trimEnd()}…`;
}

// Keep the GitHub Pages briefing link right below the opening line so it stays
// visible above LinkedIn's "...more" fold even for older archived captions.
export function promotePagesLink(text) {
  const lines = text.split('\n');
  const idx = lines.findIndex((line) => /^Full briefing & broadsheet:\s*https:\/\//i.test(line.trim()));
  if (idx <= 2) return text;
  const [linkLine] = lines.splice(idx, 1);
  lines.splice(1, 0, '', linkLine.trim());
  return lines.join('\n').replace(/\n{3,}/g, '\n\n').trim();
}

// w_member_social can publish posts but cannot create comments (that needs the
// partner-level Community Management API), so by default the source block is
// merged into the commentary, before the hashtags.
export function mergeCaption(commentary, firstComment, onDrop = () => {}) {
  const promoted = promotePagesLink(commentary);
  if (!firstComment) return promoted;
  const body = promoted.replace(
    /Primary links in the first comment below\./i,
    'Primary links below.',
  );
  const lines = body.split('\n');
  const tagIndex = lines.findLastIndex((line) => /^\s*#[A-Za-z]/.test(line));
  const block = ['', 'Primary links:', ...firstComment.split('\n'), ''];
  if (tagIndex === -1) lines.push(...block);
  else lines.splice(tagIndex, 0, ...block);

  const normalize = (value) => value.join('\n').replace(/\n{3,}/g, '\n\n').trim();
  const fits = (value) => value.length <= MAX_COMMENTARY && escapeLittleText(value).length <= MAX_COMMENTARY;
  let merged = normalize(lines);
  const primaryIndex = lines.indexOf('Primary links:');

  // Drop the least important source lines first so the post stays under the
  // commentary limit (including Little Text escapes) instead of failing on API call.
  while (!fits(merged)) {
    const drop = lines.findLastIndex((line, index) =>
      index > primaryIndex &&
      /^(#\d+|\[(TOP REPO|STANDOUT PAPER|TRENDING MODEL|BY THE NUMBERS)\])/.test(line.trim()),
    );
    if (drop === -1) break;
    onDrop(lines[drop]);
    lines.splice(drop, 1);
    merged = normalize(lines);
  }

  if (!fits(merged)) {
    if (primaryIndex === -1) {
      throw new Error(`commentary is ${escapeLittleText(merged).length} chars; LinkedIn allows ${MAX_COMMENTARY}`);
    }
    onDrop(`entire Primary links block (${Math.max(0, lines.length - primaryIndex)} lines)`);
    const tagIndex = lines.findIndex(
      (line, index) => index > primaryIndex && /^\s*#[A-Za-z]/.test(line),
    );
    lines.splice(primaryIndex, (tagIndex === -1 ? lines.length : tagIndex) - primaryIndex);
    merged = normalize(lines)
      .replace(/^Primary links below\.\n?/, '')
      .replace(/\nPrimary links below\.\n/, '\n');
  }
  if (!fits(merged)) {
    throw new Error(`commentary body is ${escapeLittleText(merged).length} chars; LinkedIn allows ${MAX_COMMENTARY}`);
  }
  return merged;
}

export function validatePost({ text, firstComment = '', visibility = 'PUBLIC' }) {
  if (!VISIBILITIES.has(visibility)) throw new Error(`visibility must be PUBLIC or CONNECTIONS, got ${visibility}`);
  const escapedLength = escapeLittleText(text).length;
  if (escapedLength > MAX_COMMENTARY) throw new Error(`commentary is ${escapedLength} chars (escaped); LinkedIn allows ${MAX_COMMENTARY}`);
  if (firstComment.length > MAX_COMMENT) throw new Error(`first comment is ${firstComment.length} chars; LinkedIn allows ${MAX_COMMENT}`);
}

export function buildPostBody({ author, text, visibility = 'PUBLIC', media = null, altText = '' }) {
  return {
    author,
    commentary: escapeLittleText(text),
    visibility,
    distribution: { feedDistribution: 'MAIN_FEED', targetEntities: [], thirdPartyDistributionChannels: [] },
    lifecycleState: 'PUBLISHED',
    isReshareDisabledByAuthor: false,
    ...(media ? { content: { media: { id: media, ...(altText ? { altText } : {}) } } } : {}),
  };
}

async function loadAuth() {
  const apiBase = resolveApiBase();
  const envToken = process.env.LINKEDIN_ACCESS_TOKEN;
  const envUrn = process.env.LINKEDIN_PERSON_URN;
  const isGateway = apiBase !== DEFAULT_API;

  if (isGateway) {
    if (envToken) {
      throw new Error('Refusing to send LINKEDIN_ACCESS_TOKEN when LINKEDIN_API_BASE connector gateway is set');
    }
    if (!envUrn) {
      throw new Error('LINKEDIN_PERSON_URN is required when using LINKEDIN_API_BASE connector gateway');
    }
    const expiresAt = process.env.LINKEDIN_TOKEN_EXPIRES_AT;
    if (!expiresAt) {
      throw new Error('LINKEDIN_TOKEN_EXPIRES_AT is required when using LINKEDIN_API_BASE connector gateway');
    }
    const expires = Date.parse(expiresAt);
    if (!Number.isFinite(expires) || expires < Date.now()) {
      throw new Error(`Token expired or invalid (${expiresAt}). Rotate the LinkedIn connector token.`);
    }
    return { accessToken: null, personUrn: envUrn, apiBase, viaConnector: true };
  }

  if (envToken || envUrn) {
    if (!envToken || !envUrn) {
      throw new Error('set both LINKEDIN_ACCESS_TOKEN and LINKEDIN_PERSON_URN, or neither');
    }
    const expiresAt = process.env.LINKEDIN_TOKEN_EXPIRES_AT;
    if (expiresAt) {
      const expires = Date.parse(expiresAt);
      if (!Number.isFinite(expires) || expires < Date.now()) {
        throw new Error(`Token expired or invalid (${expiresAt}). Run: node scripts/linkedin_renew.mjs`);
      }
    }
    return { accessToken: envToken, personUrn: envUrn, apiBase, viaConnector: false };
  }

  if (!existsSync(TOKEN_FILE)) throw new Error(`Missing ${TOKEN_FILE}. Run: node scripts/linkedin_oauth.mjs`);
  const token = JSON.parse(readFileSync(TOKEN_FILE, 'utf8'));
  if (typeof token?.accessToken !== 'string' || !token.accessToken || typeof token?.personUrn !== 'string' || !token.personUrn) {
    throw new Error(`invalid token file ${TOKEN_FILE}: missing accessToken or personUrn`);
  }
  const expires = Date.parse(token.expiresAt);
  if (!Number.isFinite(expires) || expires < Date.now()) {
    throw new Error(`Token expired or invalid (${token.expiresAt}). Run: node scripts/linkedin_renew.mjs`);
  }
  return { ...token, apiBase, viaConnector: false };
}

function headers(auth, json = true) {
  return {
    ...(auth.accessToken ? { Authorization: `Bearer ${auth.accessToken}` } : {}),
    'X-Restli-Protocol-Version': '2.0.0',
    'LinkedIn-Version': VERSION,
    ...(json ? { 'Content-Type': 'application/json' } : {}),
  };
}

async function uploadImage(auth, imagePath) {
  const apiBase = auth.apiBase ?? DEFAULT_API;
  const init = await fetchWithTimeout(`${apiBase}/rest/images?action=initializeUpload`, {
    method: 'POST',
    headers: headers(auth),
    body: JSON.stringify({ initializeUploadRequest: { owner: auth.personUrn } }),
  });
  const initText = await init.text();
  if (init.status !== 200) throw new Error(`initializeUpload ${init.status}: ${initText.slice(0, 300)}`);
  let initJson;
  try {
    initJson = JSON.parse(initText);
  } catch {
    throw new Error(`initializeUpload returned non-JSON (${init.status}): ${initText.slice(0, 200)}`);
  }
  const { value } = initJson;
  if (!value?.uploadUrl || typeof value?.image !== 'string' || !/^urn:li:image:/.test(value.image)) {
    throw new Error(`initializeUpload returned an unexpected payload: ${initText.slice(0, 200)}`);
  }

  const bytes = await readFile(imagePath);
  const uploadTarget = resolveUploadUrl(value.uploadUrl, apiBase);
  const put = await fetchWithTimeout(uploadTarget, {
    method: 'PUT',
    headers: {
      ...(auth.accessToken ? { Authorization: `Bearer ${auth.accessToken}` } : {}),
      'Content-Type': 'image/png',
    },
    body: bytes,
  });
  const putContentType = (put.headers.get('content-type') || '').toLowerCase();
  if (![200, 201].includes(put.status) || putContentType.includes('text/html')) {
    throw new Error(`image upload ${put.status}: ${(await put.text()).slice(0, 300)}`);
  }
  return value.image;
}

async function addComment(auth, postUrn, text) {
  const apiBase = auth.apiBase ?? DEFAULT_API;
  const res = await fetchWithTimeout(`${apiBase}/rest/socialActions/${encodeURIComponent(postUrn)}/comments`, {
    method: 'POST',
    headers: headers(auth),
    body: JSON.stringify({ actor: auth.personUrn, object: postUrn, message: { text } }),
  });
  if (!res.ok) throw new Error(`comment ${res.status}: ${(await res.text()).slice(0, 300)}`);
  return res.headers.get('x-restli-id');
}

export async function publishPost({
  text,
  imagePath,
  visibility = 'PUBLIC',
  altText = '',
  firstComment = '',
  onBeforeCreate = null,
  onPostCreated = null,
}) {
  validatePost({ text, firstComment, visibility });
  const auth = await loadAuth();
  const apiBase = auth.apiBase ?? DEFAULT_API;
  const media = imagePath ? await uploadImage(auth, imagePath) : null;
  const body = buildPostBody({ author: auth.personUrn, text, visibility, media, altText });

  if (typeof onBeforeCreate === 'function') onBeforeCreate();

  const res = await fetchWithTimeout(`${apiBase}/rest/posts`, {
    method: 'POST',
    headers: headers(auth),
    body: JSON.stringify(body),
  });
  const postUrn = res.headers.get('x-restli-id');
  if (res.status !== 201) {
    const err = new Error(`create post ${res.status}: ${(await res.text()).slice(0, 300)}`);
    err.status = res.status;
    throw err;
  }
  if (!postUrn) {
    const err = new Error('post created but LinkedIn returned no x-restli-id; check the profile before retrying');
    err.ambiguous = true;
    throw err;
  }

  const url = `https://www.linkedin.com/feed/update/${postUrn}/`;
  if (typeof onPostCreated === 'function') {
    onPostCreated({ postUrn, url });
  }

  let commentUrn = null;
  let commentError = null;
  if (firstComment) {
    try {
      commentUrn = await addComment(auth, postUrn, firstComment);
    } catch (error) {
      // The post is live; a missing comment must not trigger a duplicate post.
      commentError = error.message;
      console.warn('WARNING: post published but the first comment failed:', commentError);
    }
  }

  return {
    postUrn,
    url,
    commentUrn,
    commentError,
  };
}

export async function deletePost(urn) {
  const auth = await loadAuth();
  const apiBase = auth.apiBase ?? DEFAULT_API;
  const res = await fetchWithTimeout(`${apiBase}/rest/posts/${encodeURIComponent(urn)}`, {
    method: 'DELETE',
    headers: headers(auth, false),
  });
  if (res.status !== 204) {
    const error = new Error(`delete ${res.status}: ${await res.text()}`);
    error.status = res.status;
    throw error;
  }
  return true;
}

function readMarker(file) {
  try {
    return JSON.parse(readFileSync(file, 'utf8'));
  } catch (error) {
    throw new Error(`invalid ledger ${file}: ${error.message}`);
  }
}

function writeMarker(file, data) {
  const temp = `${file}.tmp`;
  writeFileSync(temp, JSON.stringify(data, null, 2) + '\n');
  renameSync(temp, file);
}

function removeMatchingMarkers(urn) {
  const base = path.join(ROOT, 'editions');
  const removed = [];
  if (!existsSync(base)) return removed;
  for (const year of readdirSync(base, { withFileTypes: true })) {
    if (!year.isDirectory() || !/^\d{4}$/.test(year.name)) continue;
    for (const month of readdirSync(path.join(base, year.name), { withFileTypes: true })) {
      if (!month.isDirectory() || !/^\d{2}$/.test(month.name)) continue;
      for (const day of readdirSync(path.join(base, year.name, month.name), { withFileTypes: true })) {
        if (!day.isDirectory() || !/^\d{2}$/.test(day.name)) continue;
        const file = path.join(base, year.name, month.name, day.name, 'linkedin-post.json');
        if (!existsSync(file)) continue;
        try {
          if (JSON.parse(readFileSync(file, 'utf8')).postUrn === urn) {
            unlinkSync(file);
            removed.push(file);
          }
        } catch {
          // An unreadable ledger is not a post deletion failure.
        }
      }
    }
  }
  return removed;
}

function findLatestEdition() {
  const base = path.join(ROOT, 'editions');
  if (!existsSync(base)) throw new Error(`Missing ${base}; run the daily generator first`);
  const dates = [];
  for (const year of readdirSync(base, { withFileTypes: true })) {
    if (!year.isDirectory() || !/^\d{4}$/.test(year.name)) continue;
    for (const month of readdirSync(path.join(base, year.name), { withFileTypes: true })) {
      if (!month.isDirectory() || !/^\d{2}$/.test(month.name)) continue;
      for (const day of readdirSync(path.join(base, year.name, month.name), { withFileTypes: true })) {
        if (!day.isDirectory() || !/^\d{2}$/.test(day.name)) continue;
        const dir = path.join(base, year.name, month.name, day.name);
        if (existsSync(path.join(dir, 'linkedin.png')) && existsSync(path.join(dir, 'linkedin-caption.txt'))) {
          dates.push(`${year.name}-${month.name}-${day.name}`);
        }
      }
    }
  }
  dates.sort();
  if (dates.length === 0) throw new Error('No rendered editions with linkedin.png and linkedin-caption.txt found');
  return dates.at(-1);
}

const SPEC = {
  publish: {
    flags: ['dry-run', 'force', 'latest', 'first-comment', 'full-caption'],
    values: ['date', 'visibility', 'if-published'],
  },
  text: { flags: ['dry-run'], values: ['text', 'visibility'] },
  delete: { flags: ['dry-run'], values: ['urn'] },
};

async function main() {
  const { command, options } = parseCommand(process.argv, SPEC);
  const dryRun = Boolean(options['dry-run']);

  if (command === 'delete') {
    const urn = options.urn;
    if (!urn) throw new Error('Pass --urn "urn:li:share:..."');
    if (!/^urn:li:(share|ugcPost):\d+$/.test(urn)) throw new Error(`Invalid post URN: ${urn}`);
    if (dryRun) {
      console.log('DRY RUN: would delete', urn);
      return;
    }
    try {
      await deletePost(urn);
      console.log('DELETED', urn);
    } catch (error) {
      if (error.status !== 404) throw error;
      console.log('ALREADY GONE', urn);
    }
    for (const file of removeMatchingMarkers(urn)) console.log('REMOVED LEDGER', file);
    return;
  }

  if (command === 'text') {
    const text = options.text;
    if (!text) throw new Error('Pass --text "..."');
    const visibility = options.visibility ?? 'PUBLIC';
    validatePost({ text, visibility });
    if (dryRun) {
      console.log(`DRY RUN: would publish ${text.length} chars, visibility ${visibility}`);
      return;
    }
    const result = await publishPost({ text, visibility });
    console.log('PUBLISHED', result.postUrn);
    console.log(result.url);
    return;
  }

  if (options.date && options.latest) throw new Error('pass --date or --latest, not both');
  const date = options.date ?? (options.latest ? findLatestEdition() : null);
  if (!date) throw new Error('Pass --date YYYY-MM-DD or --latest');
  if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new Error(`--date must be YYYY-MM-DD, got ${date}`);
  const [y, m, d] = date.split('-');
  const dir = path.join(ROOT, 'editions', y, m, d);
  const imagePath = path.join(dir, 'linkedin.png');
  const captionPath = path.join(dir, 'linkedin-caption.txt');
  const markerPath = path.join(dir, 'linkedin-post.json');
  const visibility = options.visibility ?? 'PUBLIC';
  const ifPublished = options['if-published'] ?? 'error';
  const force = Boolean(options.force);
  const fullCaption = Boolean(options['full-caption'] || options['first-comment']);
  if (!['error', 'skip'].includes(ifPublished)) throw new Error('--if-published must be error or skip');
  if (!existsSync(imagePath)) throw new Error(`Missing ${imagePath}`);
  if (fullCaption && !existsSync(captionPath)) throw new Error(`Missing ${captionPath}`);

  const prior = existsSync(markerPath) ? readMarker(markerPath) : null;
  const priorLive = Boolean(prior && typeof prior.postUrn === 'string' && prior.postUrn);
  const history = [
    ...(prior?.previous ?? []),
    ...(priorLive ? [{ postUrn: prior.postUrn, url: prior.url, replacedAt: new Date().toISOString() }] : []),
  ];

  if (prior && !priorLive && !force && !dryRun) {
    throw new Error(
      `Previous replace for ${date} did not finish (started ${prior.startedAt ?? 'unknown'}); ` +
      `inspect the profile, then re-run with --force or delete ${markerPath}`,
    );
  }
  if (priorLive && !force && !dryRun) {
    if (ifPublished === 'skip') {
      console.log(`SKIP: ${date} already published (${prior.postUrn})`);
      return;
    }
    throw new Error(`Edition ${date} was already published (${prior.postUrn}). Use --force to replace it.`);
  }

  let postText;
  let comment = '';
  if (fullCaption) {
    const raw = await readFile(captionPath, 'utf8');
    const { commentary, firstComment } = parseCaption(raw);
    postText = options['first-comment']
      ? promotePagesLink(commentary)
      : mergeCaption(commentary, firstComment, (line) => {
          console.warn('WARNING: dropping source line to fit the commentary limit:', line.slice(0, 80));
        });
    comment = options['first-comment']
      ? (() => {
          if (firstComment.length > MAX_COMMENT) {
            console.warn(`WARNING: first comment is ${firstComment.length} chars; truncating to ${MAX_COMMENT}`);
            return truncateComment(firstComment);
          }
          return firstComment;
        })()
      : '';
  } else {
    postText = buildBriefingCommentary(date);
  }
  validatePost({ text: postText, firstComment: comment, visibility });
  const bytes = readFileSync(imagePath).length;
  const escapedChars = escapeLittleText(postText).length;

  if (dryRun) {
    if (priorLive) {
      console.log(
        force
          ? `DRY RUN: would delete ${prior.postUrn} and replace ${date}`
          : `DRY RUN: ${date} already published (${prior.postUrn}); ${ifPublished === 'skip' ? 'a real run would skip' : 'a real run would need --force'}`,
      );
    } else if (prior) {
      console.log(`DRY RUN: previous replace for ${date} did not finish; a real run needs --force`);
    }
    console.log(
      `DRY RUN: would publish ${date} — ${postText.length} commentary chars (${escapedChars} escaped), ` +
      `${comment.length} comment chars, ${bytes} image bytes, visibility ${visibility}`,
    );
    return;
  }

  if (priorLive && force) {
    console.log(`REPLACING ${date}: deleting ${prior.postUrn} first.`);
    try {
      await deletePost(prior.postUrn);
    } catch (error) {
      // A post removed by hand is fine; any other failure must stop the
      // replace before a duplicate is published.
      if (error.status !== 404) throw error;
    }
    // The old post is gone. A tombstone tells a retry (and CI) that the
    // edition is not live, without claiming a post URN that no longer exists.
    writeMarker(markerPath, {
      replacing: true,
      previous: history,
      startedAt: new Date().toISOString(),
    });
  }

  const replacing = Boolean(priorLive && force);
  let createdPost = null;
  let result;
  try {
    result = await publishPost({
      text: postText,
      imagePath,
      visibility,
      altText: `AI Trends Daily edition ${date}`,
      firstComment: comment,
      onBeforeCreate: () => {
        // Persist a pending marker BEFORE POST /rest/posts so an ambiguous timeout
        // or crash never allows an automated retry to double-post.
        writeMarker(markerPath, {
          status: 'pending',
          ...(replacing ? { replacing: true } : {}),
          visibility,
          startedAt: new Date().toISOString(),
          ...(history.length > 0 ? { previous: history } : {}),
        });
      },
      onPostCreated: ({ postUrn, url }) => {
        createdPost = { postUrn, url };
        // Persist postUrn immediately on 201 before attempting optional firstComment.
        writeMarker(markerPath, {
          postUrn,
          url,
          commentUrn: null,
          visibility,
          publishedAt: new Date().toISOString(),
          ...(history.length > 0 ? { previous: history } : {}),
        });
      },
    });
  } catch (error) {
    // Only clear a fresh pending marker on clean client-side rejection (400/401/403/422)
    // where LinkedIn definitely did not create a post. On network/timeout/5xx/ambiguous
    // errors, keep the pending marker so automated retries block for operator review.
    const definitelyNotCreated =
      !createdPost && !error.ambiguous && [400, 401, 403, 422].includes(error.status);
    if (definitelyNotCreated && !replacing && existsSync(markerPath)) {
      try {
        unlinkSync(markerPath);
      } catch {
        // Best-effort cleanup.
      }
    }
    throw error;
  }

  console.log('PUBLISHED', result.postUrn);
  console.log(result.url);

  try {
    writeMarker(markerPath, {
      postUrn: result.postUrn,
      url: result.url,
      commentUrn: result.commentUrn,
      ...(result.commentError ? { commentError: true } : {}),
      visibility,
      publishedAt: new Date().toISOString(),
      ...(history.length > 0 ? { previous: history } : {}),
    });
    console.log('MARKER', markerPath);
  } catch (error) {
    throw new Error(
      `post is live at ${result.url} but the ledger was not written (${error.message}); ` +
      `create ${markerPath} with {"postUrn":"${result.postUrn}"} before re-running`,
    );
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
