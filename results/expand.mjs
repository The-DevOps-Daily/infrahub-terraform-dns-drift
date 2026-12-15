import { chromium } from "playwright";
const base = "http://127.0.0.1:8000", P = "/proposed-changes/18f18c5e-7b56-6545-3658-c512e4ac9450";
const b = await chromium.launch(); const p = await b.newPage({ viewport: { width: 1440, height: 1000 } });
await p.goto(base + "/login");
await p.locator("input").first().fill("admin"); await p.locator("input[type=password]").fill("infrahub"); await p.keyboard.press("Enter");
await p.waitForTimeout(4000);
const clip = { x: 262, y: 56, width: 1176, height: 900 };
await p.goto(base + P + "/artifacts"); await p.waitForTimeout(4000);
await p.getByText("fra.lab.test - zone-terraform").click(); await p.waitForTimeout(4000);
await p.screenshot({ path: "/shots/pc-artifacts-open.png", clip });
await p.goto(base + P + "/data"); await p.waitForTimeout(4000);
const rows = p.getByText("Updated"); const n = await rows.count();
for (let i = 0; i < n; i++) { await rows.nth(i).click().catch(()=>{}); await p.waitForTimeout(800); }
await p.waitForTimeout(2000);
await p.screenshot({ path: "/shots/pc-data-open.png", clip });
await p.goto(base + P + "/checks"); await p.waitForTimeout(4000);
await p.screenshot({ path: "/shots/pc-checks-crop.png", clip });
await b.close();
