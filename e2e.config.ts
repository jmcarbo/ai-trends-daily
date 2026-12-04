import type { E2EConfig } from 'e2e';

// The suite exercises LinkedIn's official REST API with the token minted by
// `node scripts/linkedin_oauth.mjs`. It needs no browser and no model, so it
// runs the same locally and in CI.
export default {
  projectId: 'ai-trends-daily',
  tests: 'tests/**/*.e2e.ts',
  workers: 1,
  timeout: 60_000,
  targets: [{ name: 'linkedin-api', platform: 'web' }],
} satisfies E2EConfig;
