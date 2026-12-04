// Pre-fills the LinkedIn Page creation form in the attached Chrome.
// Human completes reCAPTCHA and clicks "Create page".
// Usage: node scripts/linkedin_page_setup.mjs
import { chromium } from 'playwright-core';
import { mkdirSync, readFileSync } from 'node:fs';

const pagesBaseUrl = JSON.parse(readFileSync('config.json', 'utf8')).pages_base_url;
mkdirSync('.e2e', { recursive: true });

const CDP = process.env.CDP_URL ?? 'http://127.0.0.1:9222';

const page = {
  name: 'AI Trends Daily',
  vanity: 'ai-trends-daily-briefing',
  website: `${pagesBaseUrl}/`,
  industry: 'Online Audio and Video Media',
  size: '2–10 employees',
  type: 'Self-employed',
  tagline: 'A verified daily briefing on AI trends, tools and research.',
  logo: 'assets/linkedin-app-logo.png',
};

const browser = await chromium.connectOverCDP(CDP);
const ctx = browser.contexts()[0];
const p = await ctx.newPage();
p.setDefaultTimeout(45_000);
await p.goto('https://www.linkedin.com/company/setup/new/', { waitUntil: 'domcontentloaded' });
await p.getByText('Company', { exact: true }).first().click();

await p.waitForSelector('input[placeholder*="organization’s name" i]', { timeout: 45_000 });
const name = p.locator('input[placeholder*="organization’s name" i]');
const vanity = p.locator('input[placeholder*="unique LinkedIn address" i]');
const website = p.locator('input[placeholder*="Begin with http" i]');
const industry = p.locator('input[placeholder*="Information Services" i]');
const tagline = p.locator('textarea[placeholder*="information services firm" i]');

await name.fill(page.name);
await website.fill(page.website);
await industry.click();
await industry.fill('');
await industry.type(page.industry, { delay: 80 });
const option = p.getByRole('option', { name: new RegExp(page.industry.split(' ')[0], 'i') }).first();
await option.click({ timeout: 15_000 }).catch(async () => {
  await p.waitForTimeout(1500);
  await p.getByText(page.industry, { exact: true }).first().click();
});
await p.locator('select[id*="ORGANIZATION-SIZE"]').selectOption({ label: page.size });
await p.locator('select[id*="ORGANIZATION-TYPE"]').selectOption({ label: page.type });
await p.locator('input[type="file"]').first().setInputFiles(page.logo);
await tagline.fill(page.tagline);
// Fill the public URL last: Ember re-renders this field after the typeahead
// and logo upload, resetting it to the name-derived slug.
await vanity.fill(page.vanity);
const terms = p.locator('input[type="checkbox"]').first();
if (!(await terms.isChecked())) await terms.check({ force: true });
await p.waitForTimeout(2500);

const errors = await p.evaluate(() =>
  [...document.querySelectorAll('[role="alert"], .artdeco-inline-feedback--error')]
    .map((e) => e.innerText.trim()).filter(Boolean)
);
console.log('ERRORS:', JSON.stringify(errors));
console.log('READY: form pre-filled. Solve reCAPTCHA and click "Create page".');
console.log('TAB:', p.url());
await p.screenshot({ path: '.e2e/linkedin-page-form.png', fullPage: true });
await browser.close();
