// Renders the square app logo LinkedIn requires (≥100px per side).
// Usage: node scripts/render_app_logo.mjs [out.png]
import { chromium } from 'playwright-core';
import { mkdir } from 'node:fs/promises';
import { dirname, resolve } from 'node:path';

const out = resolve(process.argv[2] ?? 'assets/linkedin-app-logo.png');
const size = 512;

const html = `<!doctype html>
<html><head><meta charset="utf-8"><style>
  * { margin: 0; box-sizing: border-box; }
  html, body { width: ${size}px; height: ${size}px; }
  body {
    background: #f4f0e6;
    color: #14110d;
    font-family: "Helvetica Neue", Helvetica, Arial, sans-serif;
    display: grid;
    grid-template-rows: 1fr auto;
    padding: 52px;
  }
  .rule { height: 6px; background: #14110d; margin-bottom: 34px; }
  .ai {
    font-family: Georgia, "Times New Roman", serif;
    font-size: 190px;
    line-height: .82;
    letter-spacing: -10px;
    font-weight: 700;
  }
  .trends {
    margin-top: 14px;
    font-size: 40px;
    font-weight: 800;
    letter-spacing: 9px;
  }
  .daily {
    font-size: 40px;
    font-weight: 800;
    letter-spacing: 9px;
    color: #b23a25;
  }
  .foot {
    display: flex;
    align-items: center;
    gap: 14px;
    margin-top: 34px;
    font-size: 17px;
    letter-spacing: 2.4px;
    text-transform: uppercase;
    color: #4a433a;
  }
  .dot { width: 18px; height: 18px; border-radius: 50%; background: #b23a25; }
</style></head>
<body>
  <div>
    <div class="rule"></div>
    <div class="ai">AI</div>
    <div class="trends">TRENDS</div>
    <div class="daily">DAILY</div>
  </div>
  <div class="foot"><span class="dot"></span> Verified daily briefing</div>
</body></html>`;

const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: size, height: size }, deviceScaleFactor: 1 });
await page.setContent(html);
await mkdir(dirname(out), { recursive: true });
await page.screenshot({ path: out, type: 'png' });
await browser.close();
console.log(`WROTE ${out} (${size}x${size})`);
