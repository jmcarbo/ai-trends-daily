import { test, expect } from 'e2e';
import { z } from 'zod';
import { readFileSync } from 'node:fs';

const token = (() => {
  try {
    return JSON.parse(readFileSync('.secrets/linkedin-token.json', 'utf8'));
  } catch {
    return null;
  }
})();
const api = 'https://api.linkedin.com';
const headers = {
  Authorization: `Bearer ${token?.accessToken ?? ''}`,
  'LinkedIn-Version': '202611',
  'X-Restli-Protocol-Version': '2.0.0',
};

const Profile = z.object({
  sub: z.string().min(1),
  name: z.string().min(1),
});

test('the stored token identifies the publishing account and keeps the post scope', async ({ request }) => {
  test.skip(!token, 'missing .secrets/linkedin-token.json — run: npm run linkedin:auth');
  if (!token) return;

  const response = await request.get(`${api}/v2/userinfo`, { headers });
  expect(response).toBeOK();

  const me = expect(await response.json()).toMatchSchema(Profile);
  expect(`urn:li:person:${me.sub}`).toBe(token.personUrn);
  expect(token.scope.split(',').map((scope: string) => scope.trim())).toContain('w_member_social');
  expect(Date.parse(token.expiresAt)).toBeGreaterThan(Date.now());
});

test('the token can initialize an image upload owned by the member', async ({ request }) => {
  test.skip(!token, 'missing .secrets/linkedin-token.json — run: npm run linkedin:auth');
  if (!token) return;

  const response = await request.post(`${api}/rest/images?action=initializeUpload`, {
    headers,
    json: { initializeUploadRequest: { owner: token.personUrn } },
  });
  expect(response.status).toBe(200);

  const upload = await response.json();
  expect(upload.value.image).toMatch(/^urn:li:image:/);
  expect(upload.value.uploadUrl).toMatch(/^https:\/\//);
  expect(upload.value.uploadUrlExpiresAt).toBeGreaterThan(Date.now());
});
