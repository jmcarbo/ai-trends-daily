// Publishes an edition (text + 2160x2700 PNG) to LinkedIn via the official API.
//
//   node scripts/linkedin_publish.mjs text --text "hello" --visibility CONNECTIONS
//   node scripts/linkedin_publish.mjs publish --date 2026-12-04
//   node scripts/linkedin_publish.mjs delete --urn "urn:li:share:..."
//
// Credentials: .secrets/linkedin-token.json (from scripts/linkedin_oauth.mjs)
// or LINKEDIN_ACCESS_TOKEN plus LINKEDIN_PERSON_URN in the environment.
import { readFile } from 'node:fs/promises';
import { existsSync } from 'node:fs';
import path from 'node:path';

const API = 'https://api.linkedin.com';
const VERSION = '202611';

async function loadAuth() {
  if (process.env.LINKEDIN_ACCESS_TOKEN && process.env.LINKEDIN_PERSON_URN) {
    return { accessToken: process.env.LINKEDIN_ACCESS_TOKEN, personUrn: process.env.LINKEDIN_PERSON_URN };
  }
  const file = '.secrets/linkedin-token.json';
  if (!existsSync(file)) throw new Error(`Missing ${file}. Run: node scripts/linkedin_oauth.mjs`);
  const token = JSON.parse(await readFile(file, 'utf8'));
  if (new Date(token.expiresAt) < new Date()) throw new Error(`Token expired ${token.expiresAt}. Run: node scripts/linkedin_oauth.mjs`);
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
  const initBody = await init.json();
  if (!init.ok) throw new Error(`initializeUpload ${init.status}: ${JSON.stringify(initBody)}`);

  const { uploadUrl, image } = initBody.value;
  const bytes = await readFile(imagePath);
  const put = await fetch(uploadUrl, {
    method: 'PUT',
    headers: { Authorization: `Bearer ${auth.accessToken}`, 'Content-Type': 'image/png' },
    body: bytes,
  });
  if (!put.ok) throw new Error(`image upload ${put.status}: ${await put.text()}`);
  return image;
}

export async function publishPost({ text, imagePath, visibility = 'PUBLIC', altText = '' }) {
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
  return { postUrn, url: postUrn ? `https://www.linkedin.com/feed/update/${postUrn}/` : null };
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
  const i = process.argv.indexOf(`--${name}`);
  return i === -1 ? fallback : process.argv[i + 1];
}

async function main() {
  const command = process.argv[2];
  if (command === 'delete') {
    const urn = arg('urn');
    if (!urn) throw new Error('Pass --urn "urn:li:share:..."');
    await deletePost(urn);
    console.log('DELETED', urn);
    return;
  }

  if (command === 'text') {
    const text = arg('text');
    if (!text) throw new Error('Pass --text "..."');
    const result = await publishPost({ text, visibility: arg('visibility', 'PUBLIC') });
    console.log('PUBLISHED', result.postUrn);
    console.log(result.url);
    return;
  }

  if (command === 'publish') {
    const date = arg('date', new Date().toISOString().slice(0, 10));
    const [y, m, d] = date.split('-');
    const dir = path.join('editions', y, m, d);
    const imagePath = path.join(dir, 'linkedin.png');
    const captionPath = path.join(dir, 'linkedin-caption.txt');
    if (!existsSync(imagePath)) throw new Error(`Missing ${imagePath}`);
    const text = await readFile(captionPath, 'utf8');
    const result = await publishPost({
      text,
      imagePath,
      visibility: arg('visibility', 'PUBLIC'),
      altText: `AI Trends Daily edition ${date}`,
    });
    console.log('PUBLISHED', result.postUrn);
    console.log(result.url);
    return;
  }

  console.error('Usage: node scripts/linkedin_publish.mjs <publish|text|delete> [options]');
  process.exit(2);
}

if (import.meta.url === `file://${process.argv[1]}`) {
  main().catch((error) => {
    console.error('ERROR', error.message);
    process.exit(1);
  });
}
