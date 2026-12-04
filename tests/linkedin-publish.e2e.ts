import { describe, test as base, expect } from 'e2e';
import { API, apiHeaders, loadLinkedInAuth } from './linkedin-auth';

const auth = loadLinkedInAuth();
const enabled = process.env.LINKEDIN_E2E_PUBLISH === '1';

// Creates a connections-only post and deletes it in teardown, even on failure.
const test = base.extend<{ temporaryPost: string }>({
  temporaryPost: async ({ request }, use) => {
    if (!auth) throw new Error('missing LinkedIn credentials — run: npm run linkedin:auth');
    const headers = apiHeaders(auth);

    let urn;
    try {
      const created = await request.post(`${API}/rest/posts`, {
        headers,
        json: {
          author: auth.personUrn,
          commentary: `AI Trends Daily end-to-end check ${Date.now()}. This post is removed by the test.`,
          visibility: 'CONNECTIONS',
          distribution: { feedDistribution: 'MAIN_FEED', targetEntities: [], thirdPartyDistributionChannels: [] },
          lifecycleState: 'PUBLISHED',
          isReshareDisabledByAuthor: true,
        },
      });
      urn = created.headers['x-restli-id'];
      expect(created.status).toBe(201);
      expect(urn).toMatch(/^urn:li:(share|ugcPost):/);
      await use(urn);
    } finally {
      if (urn) {
        try {
          const deleted = await request.delete(`${API}/rest/posts/${encodeURIComponent(urn)}`, { headers });
          if (![204, 404].includes(deleted.status)) {
            console.warn(`cleanup: delete ${urn} returned ${deleted.status}`);
          }
        } catch (error) {
          console.warn(`cleanup: could not delete ${urn}: ${error.message}`);
        }
      }
    }
  },
});

describe('LinkedIn post lifecycle', () => {
  test('creates a connections-only post', {
    skip: !enabled
      ? 'set LINKEDIN_E2E_PUBLISH=1 to allow a temporary post'
      : !auth
        ? 'missing LinkedIn credentials — run: npm run linkedin:auth'
        : false,
  }, async ({ temporaryPost }) => {
    expect(temporaryPost).toMatch(/^urn:li:(share|ugcPost):/);
  });
});
