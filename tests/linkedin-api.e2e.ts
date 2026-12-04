import { describe, test, expect } from 'e2e';
import { z } from 'zod';
import { API, apiHeaders, loadLinkedInAuth } from './linkedin-auth';

const auth = loadLinkedInAuth();
const SKIP = 'missing LinkedIn credentials — run: npm run linkedin:auth';

const Profile = z.object({
  sub: z.string().min(1),
  name: z.string().min(1),
});

describe('LinkedIn publishing credentials', () => {
  test('the stored token identifies the publishing account', async ({ request }) => {
    test.skip(!auth, SKIP);
    if (!auth) return;

    const response = await request.get(`${API}/v2/userinfo`, { headers: apiHeaders(auth) });
    expect(response).toBeOK();

    const me = expect(await response.json()).toMatchSchema(Profile);
    expect(`urn:li:person:${me.sub}`).toBe(auth.personUrn);
  });

  test('the stored token grants the member post scope', async ({ request }) => {
    test.skip(!auth?.scope, 'scope not recorded — set LINKEDIN_SCOPE or use the token file');
    if (!auth) return;

    expect(auth.scope.split(/[\s,]+/)).toContain('w_member_social');

    if (auth.source === 'file') {
      const expires = Date.parse(auth.expiresAt);
      test.skip(!Number.isFinite(expires), `invalid expiry in ${auth.expiresAt}`);
      expect(expires).toBeGreaterThan(Date.now());
    }
  });

  test('the token can initialize an image upload owned by the member', async ({ request }) => {
    test.skip(!auth, SKIP);
    if (!auth) return;

    const response = await request.post(`${API}/rest/images?action=initializeUpload`, {
      headers: apiHeaders(auth),
      json: { initializeUploadRequest: { owner: auth.personUrn } },
    });
    expect(response.status).toBe(200);

    const upload = await response.json();
    expect(upload.value.image).toMatch(/^urn:li:image:/);
    expect(upload.value.uploadUrl).toMatch(/^https:\/\//);
    expect(upload.value.uploadUrlExpiresAt).toBeGreaterThan(Date.now());
  });
});
