// Creates the LinkedIn developer app tied to the "AI Trends Daily" Page.
// Usage: node scripts/linkedin_app_setup.mjs
import { chromium } from 'playwright-core';
import { mkdirSync, readFileSync } from 'node:fs';

const pagesBaseUrl = JSON.parse(readFileSync('config.json', 'utf8')).pages_base_url;
mkdirSync('.e2e', { recursive: true });

const CDP = process.env.CDP_URL ?? 'http://127.0.0.1:9222';
const APP = {
  name: 'AI Trends Daily Publisher',
  page: 'AI Trends Daily',
  privacy: `${pagesBaseUrl}/privacy.html`,
  logo: 'assets/linkedin-app-logo.png',
};

const browser = await chromium.connectOverCDP(CDP);
const p = await browser.contexts()[0].newPage();
p.setDefaultTimeout(45_000);
await p.goto('https://www.linkedin.com/developers/apps/new', { waitUntil: 'domcontentloaded' });

const name = p.locator('#createAppNameInput');
await name.fill(APP.name);

// Associate the Page. The typeahead needs a beat before the option renders.
const company = p.locator('#associateCompanyTypeaheadInput');
await company.click();
await company.fill('');
await company.type(APP.page, { delay: 90 });
const option = p.getByRole('option', { name: new RegExp(APP.page, 'i') }).first();
await option.click({ timeout: 20_000 });
console.log('PAGE SELECTED:', await company.inputValue());

await p.locator('input[placeholder*="privacy" i], input[id*="privacy" i]').first()
  .fill(APP.privacy).catch(async () => {
    // The privacy field has no stable id; fall back to the text input after the Page field.
    const inputs = p.locator('form input[type="text"], input[type="url"]');
    await inputs.nth(2).fill(APP.privacy);
  });

await p.locator('input[type="file"]').first().setInputFiles(APP.logo);
const terms = p.locator('input[type="checkbox"]').first();
if (!(await terms.isChecked())) await terms.check({ force: true });
await p.waitForTimeout(1500);

const create = p.getByRole('button', { name: /^Create app$/ }).first();
console.log('CREATE DISABLED?', await create.isDisabled());
await create.click();
await p.waitForTimeout(10_000);

console.log('URL:', p.url());
console.log('TITLE:', await p.title());
await p.screenshot({ path: '.e2e/linkedin-app-created.png', fullPage: true });
console.log((await p.evaluate(() => document.body.innerText)).split('\n').filter(Boolean).slice(0, 40).join('\n'));
await browser.close();
