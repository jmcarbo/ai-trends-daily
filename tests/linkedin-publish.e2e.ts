import { test, expect } from 'e2e';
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

// Off by default: publishing writes to a real profile. Run with
// LINKEDIN_E2E_PUBLISH=1 to create a connections-only post and delete it.
test('the token can publish and delete a connections-only post', async ({ request }) => {
  test.skip(!token, 'missing .secrets/linkedin-token.json — run: npm run linkedin:auth');
  test.skip(process.env.LINKEDIN_E2E_PUBLISH !== '1', 'set LINKEDIN_E2E_PUBLISH=1 to allow a temporary post');
  if (!token) return;

  const created = await request.post(`${api}/rest/posts`, {
    headers,
    json: {
      author: token.personUrn,
      commentary: `AI Trends Daily end-to-end check ${Date.now()}. This post is removed by the test.`,
      visibility: 'CONNECTIONS',
      distribution: { feedDistribution: 'MAIN_FEED', targetEntities: [], thirdPartyDistributionChannels: [] },
      lifecycleState: 'PUBLISHED',
      isReshareDisabledByAuthor: true,
    },
  });
  const urn = created.headers['x-restli-id'];

  try {
    expect(created.status).toBe(201);
    expect(urn).toMatch(/^urn:li:(share|ugcPost):/);
  } finally {
    if (urn) {
      const deleted = await request.delete(`${api}/rest/posts/${encodeURIComponent(urn)}`, { headers });
      expect(deleted.status).toBe(204);
    }
  }
});
