// Log in to the Infrahub UI and screenshot pages.
// Usage: node screenshots.mjs <base-url> <out-dir> <path>=<file.png> [...]
import { chromium } from 'playwright';

const [base, outDir, ...shots] = process.argv.slice(2);
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 });
await page.goto(`${base}/login`);
await page.locator('input').first().fill('admin');
await page.locator('input[type="password"]').fill('infrahub');
await page.keyboard.press('Enter');
await page.waitForTimeout(4000);
for (const spec of shots) {
  const [path, file] = spec.split('=');
  await page.goto(`${base}${path}`);
  await page.waitForLoadState('networkidle').catch(() => {});
  await page.waitForTimeout(3000);
  await page.screenshot({ path: `${outDir}/${file}` });
  console.log('saved', file, page.url());
}
await browser.close();
