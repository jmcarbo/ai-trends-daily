// Publishes an edition (text + 2160x2700 PNG) to LinkedIn via the official API.
//
//   node scripts/linkedin_publish.mjs text --text "hello" --visibility CONNECTIONS
//   node scripts/linkedin_publish.mjs publish --date 2026-12-04
//   node scripts/linkedin_publish.mjs delete --urn "urn:li:share:..."
//
// Credentials: .secrets/linkedin-token.json (from scripts/linkedin_oauth.mjs)
// or LINKEDIN_ACCESS_TOKEN plus LINKEDIN_PERSON_URN in the environment.
import { readFile } from 'node:fs/promises';
import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs';
import { fileURLToPath, pathToFileURL } from 'node:url';
import path from 'node:path';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const API = 'https://api.linkedin.com';
const VERSION = '202611';
const VISIBILITIES = new Set(['PUBLIC', 'CONNECTIONS']);
const COMMENT_MARKER = /^---\s*FIRST COMMENT.*---\s*$/m;
const MAX_COMMENTARY = 3000;
const MAX_COMMENT = 1250;
const TOKEN_FILE = process.env.LINKEDIN_TOKEN_FILE ?? path.join(ROOT, '.secrets/linkedin-token.json');

export function parseCaption(raw) {
  const match = raw.match(COMMENT_MARKER);
  if (!match) return { commentary: raw.trim(), firstComment: '' };
  return {
    commentary: raw.slice(0, match.index).trim(),
    firstComment: raw.slice(match.index + match[0].length).trim(),
  };
}

// w_member_social can publish posts but cannot create comments (that needs the
// partner-level Community Management API), so by default the source block is
// merged into the commentary, before the hashtags.
export function mergeCaption(commentary, firstComment) {
  if (!firstComment) return commentary;
  const body = commentary.replace(
    /Primary links in the first comment below\./i,
    'Primary links below.',
  );
  const lines = body.split('\n');
  const tagIndex = lines.findLastIndex((line) => /^\s*#[A-Za-z]/.test(line));
  const block = ['', 'Primary links:', ...firstComment.split('\n'), ''];
  if (tagIndex === -1) lines.push(...block);
  else lines.splice(tagIndex, 0, ...block);

  const normalize = (value) => value.join('\n').replace(/\n{3,}/g, '\n\n').trim();
  let merged = normalize(lines);

  // Drop the least important source lines first so the post stays under the
  // commentary limit instead of failing only when the API is called.
  while (merged.length > MAX_COMMENTARY) {
    const drop = lines.findLastIndex((line) =>
      /^(#\d+|\[(TOP REPO|STANDOUT PAPER|TRENDING MODEL|BY THE NUMBERS)\])/.test(line.trim()),
    );
    if (drop === -1) break;
    lines.splice(drop, 1);
    merged = normalize(lines);
  }

  if (merged.length > MAX_COMMENTARY) {
    const cut = merged.slice(0, MAX_COMMENTARY - 1);
    merged = `${cut.slice(0, cut.lastIndexOf('\n')).trimEnd()}…`;
  }
  return merged;
}

export function validatePost({ text, firstComment = '', visibility = 'PUBLIC' }) {
  if (!VISIBILITIES.has(visibility)) throw new Error(`visibility must be PUBLIC or CONNECTIONS, got ${visibility}`);
  if (text.length > MAX_COMMENTARY) throw new Error(`commentary is ${text.length} chars; LinkedIn allows ${MAX_COMMENTARY}`);
  if (firstComment.length > MAX_COMMENT) throw new Error(`first comment is ${firstComment.length} chars; LinkedIn allows ${MAX_COMMENT}`);
}

async function loadAuth() {
  if (process.env.LINKEDIN_ACCESS_TOKEN && process.env.LINKEDIN_PERSON_URN) {
    return { accessToken: process.env.LINKEDIN_ACCESS_TOKEN, personUrn: process.env.LINKEDIN_PERSON_URN };
  }
  if (!existsSync(TOKEN_FILE)) throw new Error(`Missing ${TOKEN_FILE}. Run: node scripts/linkedin_oauth.mjs`);
  const token = JSON.parse(await readFile(TOKEN_FILE, 'utf8'));
  const expires = Date.parse(token.expiresAt);
  if (!Number.isFinite(expires) || expires < Date.now()) {
    throw new Error(`Token expired or invalid (${token.expiresAt}). Run: node scripts/linkedin_renew.mjs`);
  }
  return token;
}

function headers(auth, json = true) {
  return {
    Authorization: `Bearer ${auth.accessToken}`,
    'X-Restli-Protocol-Version': '2.0.0',
    'LinkedIn-Version': VERSION,
    ...(json ? { 'Content-Type': 'application/json' } : {}),
  };
}

async function uploadImage(auth, imagePath) {
  const init = await fetch(`${API}/rest/images?action=initializeUpload`, {
    method: 'POST',
    headers: headers(auth),
    body: JSON.stringify({ initializeUploadRequest: { owner: auth.personUrn } }),
  });
  const initText = await init.text();
  if (!init.ok) throw new Error(`initializeUpload ${init.status}: ${initText}`);
  const { value } = JSON.parse(initText);

  const bytes = await readFile(imagePath);
  const put = await fetch(value.uploadUrl, {
    method: 'PUT',
    headers: { Authorization: `Bearer ${auth.accessToken}`, 'Content-Type': 'image/png' },
    body: bytes,
  });
  if (!put.ok) throw new Error(`image upload ${put.status}: ${await put.text()}`);
  return value.image;
}

async function addComment(auth, postUrn, text) {
  const res = await fetch(`${API}/rest/socialActions/${encodeURIComponent(postUrn)}/comments`, {
    method: 'POST',
    headers: headers(auth),
    body: JSON.stringify({ actor: auth.personUrn, object: postUrn, message: { text } }),
  });
  if (!res.ok) throw new Error(`comment ${res.status}: ${await res.text()}`);
  return res.headers.get('x-restli-id');
}

export async function publishPost({ text, imagePath, visibility = 'PUBLIC', altText = '', firstComment = '' }) {
  validatePost({ text, firstComment, visibility });
  const auth = await loadAuth();
  const media = imagePath ? await uploadImage(auth, imagePath) : null;

  const body = {
    author: auth.personUrn,
    commentary: text,
    visibility,
    distribution: { feedDistribution: 'MAIN_FEED', targetEntities: [], thirdPartyDistributionChannels: [] },
    lifecycleState: 'PUBLISHED',
    isReshareDisabledByAuthor: false,
    ...(media ? { content: { media: { id: media, ...(altText ? { altText } : {}) } } } : {}),
  };

  const res = await fetch(`${API}/rest/posts`, {
    method: 'POST',
    headers: headers(auth),
    body: JSON.stringify(body),
  });
  const postUrn = res.headers.get('x-restli-id');
  if (res.status !== 201) throw new Error(`create post ${res.status}: ${await res.text()}`);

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
    url: postUrn ? `https://www.linkedin.com/feed/update/${postUrn}/` : null,
    commentUrn,
    commentError,
  };
}

export async function deletePost(urn) {
  const auth = await loadAuth();
  const res = await fetch(`${API}/rest/posts/${encodeURIComponent(urn)}`, {
    method: 'DELETE',
    headers: headers(auth, false),
  });
  if (res.status !== 204) throw new Error(`delete ${res.status}: ${await res.text()}`);
  return true;
}

function arg(name, fallback = undefined) {
  const inline = process.argv.find((value) => value.startsWith(`--${name}=`));
  if (inline) return inline.slice(name.length + 3);
  const i = process.argv.indexOf(`--${name}`);
  if (i === -1) return fallback;
  const value = process.argv[i + 1];
  if (!value || value.startsWith('-')) throw new Error(`--${name} needs a value`);
  return value;
}

function findLatestEdition() {
  const base = path.join(ROOT, 'editions');
  const dates = [];
  for (const year of readdirSync(base)) {
    if (!/^\d{4}$/.test(year)) continue;
    for (const month of readdirSync(path.join(base, year))) {
      if (!/^\d{2}$/.test(month)) continue;
      for (const day of readdirSync(path.join(base, year, month))) {
        if (!/^\d{2}$/.test(day)) continue;
        if (existsSync(path.join(base, year, month, day, 'linkedin.png'))) dates.push(`${year}-${month}-${day}`);
      }
    }
  }
  dates.sort();
  if (dates.length === 0) throw new Error('No rendered editions with linkedin.png found');
  return dates.at(-1);
}

async function main() {
  const command = process.argv[2];
  const dryRun = process.argv.includes('--dry-run');
  const force = process.argv.includes('--force');
  const separateComment = process.argv.includes('--first-comment');

  if (command === 'delete') {
    const urn = arg('urn');
    if (!urn) throw new Error('Pass --urn "urn:li:share:..."');
    if (!/^urn:li:(share|ugcPost):\d+$/.test(urn)) throw new Error(`Invalid post URN: ${urn}`);
    if (dryRun) {
      console.log('DRY RUN: would delete', urn);
      return;
    }
    await deletePost(urn);
    console.log('DELETED', urn);
    return;
  }

  if (command === 'text') {
    const text = arg('text');
    if (!text) throw new Error('Pass --text "..."');
    const visibility = arg('visibility', 'PUBLIC');
    if (dryRun) {
      console.log(`DRY RUN: would publish ${text.length} chars, visibility ${visibility}`);
      return;
    }
    const result = await publishPost({ text, visibility });
    console.log('PUBLISHED', result.postUrn);
    console.log(result.url);
    return;
  }

  if (command === 'publish') {
    const date = arg('date') ?? (process.argv.includes('--latest') ? findLatestEdition() : new Date().toISOString().slice(0, 10));
    if (!/^\d{4}-\d{2}-\d{2}$/.test(date)) throw new Error(`--date must be YYYY-MM-DD, got ${date}`);
    const [y, m, d] = date.split('-');
    const dir = path.join(ROOT, 'editions', y, m, d);
    const imagePath = path.join(dir, 'linkedin.png');
    const captionPath = path.join(dir, 'linkedin-caption.txt');
    const markerPath = path.join(dir, 'linkedin-post.json');
    const visibility = arg('visibility', 'PUBLIC');
    const ifPublished = arg('if-published', 'error');
    if (!['error', 'skip'].includes(ifPublished)) throw new Error('--if-published must be error or skip');
    if (!existsSync(imagePath)) throw new Error(`Missing ${imagePath}`);

    let prior = null;
    if (existsSync(markerPath)) {
      prior = JSON.parse(readFileSync(markerPath, 'utf8'));
      if (!force) {
        if (ifPublished === 'skip') {
          console.log(`SKIP: ${date} already published (${prior.postUrn})`);
          return;
        }
        throw new Error(`Edition ${date} was already published (${prior.postUrn}). Use --force to replace it.`);
      }
      console.log(`REPLACING ${date}: deleting ${prior.postUrn} first.`);
      try {
        await deletePost(prior.postUrn);
      } catch (error) {
        // A post removed by hand is fine; any other failure must stop the
        // replace before a duplicate is published.
        if (!/404/.test(error.message)) throw error;
      }
    }

    const raw = await readFile(captionPath, 'utf8');
    const { commentary, firstComment } = parseCaption(raw);
    const postText = separateComment ? commentary : mergeCaption(commentary, firstComment);
    const comment = separateComment ? firstComment : '';
    validatePost({ text: postText, firstComment: comment, visibility });
    const bytes = readFileSync(imagePath).length;
    if (dryRun) {
      console.log(
        `DRY RUN: would publish ${date} — ${postText.length} commentary chars, ` +
        `${comment.length} comment chars, ${bytes} image bytes, visibility ${visibility}`,
      );
      return;
    }

    const result = await publishPost({
      text: postText,
      imagePath,
      visibility,
      altText: `AI Trends Daily edition ${date}`,
      firstComment: comment,
    });
    writeFileSync(markerPath, JSON.stringify({
      postUrn: result.postUrn,
      url: result.url,
      commentUrn: result.commentUrn,
      ...(result.commentError ? { commentError: true } : {}),
      visibility,
      publishedAt: new Date().toISOString(),
      ...(prior
        ? { previous: [...(prior.previous ?? []), { postUrn: prior.postUrn, url: prior.url, replacedAt: new Date().toISOString() }] }
        : {}),
    }, null, 2) + '\n');
    console.log('PUBLISHED', result.postUrn);
    console.log(result.url);
    console.log('MARKER', markerPath);
    return;
  }

  console.error('Usage: node scripts/linkedin_publish.mjs <publish|text|delete> [options]');
  process.exit(2);
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch((error) => {
    console.error('ERROR', error.message);
    process.exit(1);
  });
}
