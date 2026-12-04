// Requests the two self-serve products needed to publish to a member profile.
// Usage: node scripts/linkedin_enable_products.mjs
import { chromium } from 'playwright-core';
import { mkdirSync } from 'node:fs';

mkdirSync('.e2e', { recursive: true });

const APP_ID = process.env.LINKEDIN_APP_ID ?? '265197295';
const PRODUCTS = ['Share on LinkedIn', 'Sign In with LinkedIn using OpenID Connect'];

const browser = await chromium.connectOverCDP(process.env.CDP_URL ?? 'http://127.0.0.1:9222');
const p = await browser.contexts()[0].newPage();
p.setDefaultTimeout(45_000);
await p.goto(`https://www.linkedin.com/developers/apps/${APP_ID}/products`, { waitUntil: 'domcontentloaded' });
await p.locator('.products-tab-blocks-container__card').first().waitFor({ timeout: 30_000 });

for (const product of PRODUCTS) {
  const card = p.locator('.products-tab-blocks-container__card').filter({ hasText: product }).first();
  await card.waitFor({ timeout: 30_000 });
  const request = card.getByRole('button', { name: /Request access/ });
  if ((await request.count()) === 0) {
    console.log(`SKIP (already added): ${product}`);
    continue;
  }
  await request.click();
  const dialog = p.getByRole('dialog');
  await dialog.waitFor({ state: 'visible' });
  const terms = dialog.locator('#legalTermsCheckbox');
  if (!(await terms.isChecked())) await terms.check({ force: true });
  await dialog.getByRole('button', { name: 'Request access' }).click();
  await p.waitForTimeout(3500);
  await p.locator('.products-tab-blocks-container__card').first().waitFor({ timeout: 30_000 });
  const toast = await p.evaluate(() => [...document.querySelectorAll('[role="alert"], .artdeco-toast-item')].map((e) => e.innerText.trim()).filter(Boolean).join(' | '));
  console.log(`REQUESTED: ${product} ${toast ? `(${toast})` : ''}`);
}

await p.screenshot({ path: '.e2e/linkedin-products.png', fullPage: true });
console.log('URL:', p.url());
await browser.close();
