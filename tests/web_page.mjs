// Browser check for the static Canada page: open it, visit every tab, and use the Job market
// tab's controls. Fails on any JavaScript error or a missing chart.
//
//   python export_site.py && (cd docs && python -m http.server 8000 &) && node tests/web_page.mjs
import { chromium } from "playwright";

const url = process.env.PAGE_URL || "http://localhost:8000/";
const browser = await chromium.launch();
const page = await browser.newPage({ viewport: { width: 1400, height: 1000 } });
const errors = [];
page.on("pageerror", e => errors.push(String(e)));
page.on("console", m => { if (m.type() === "error") errors.push(m.text()); });

await page.goto(url, { waitUntil: "networkidle" });
await page.waitForSelector("#app:not([hidden])");
const tabs = await page.$$eval("#tabs button", bs => bs.map(b => b.textContent));
if (!tabs.includes("Job market")) throw new Error(`No Job market tab: ${tabs.join(", ")}`);
for (const tab of tabs) {
  await page.click(`#tabs button:text-is("${tab}")`);
  await page.waitForTimeout(300);
}

await page.click('#tabs button:text-is("Job market")');
await page.waitForSelector("#job-growth .main-svg");
const count = async () => page.$$eval("#job-table tbody tr", rows => rows.length);
const bars = async () => page.$$eval("#job-growth .bars .point", p => p.length);
console.log(`broad: ${await count()} table rows, ${await bars()} bars`);
if (await count() !== 10) throw new Error("expected 10 broad categories in the table");
await page.selectOption("#job-level", "major");
await page.waitForTimeout(300);
console.log(`major: ${await count()} table rows, ${await bars()} bars`);
if (await count() < 40) throw new Error("expected about 45 major groups in the table");
const options = await page.$$eval("#job-occupation option", o => o.map(x => x.textContent));
await page.selectOption("#job-occupation", options[2]);
await page.waitForTimeout(300);
const traces = await page.$$eval("#job-trend .scatterlayer .trace", t => t.length);
console.log(`trend chart for ${options[2]}: ${traces} traces`);
if (traces < 2) throw new Error("trend chart should show history and forecast");
console.log(await page.$eval("#job-cards", el => el.innerText.replace(/\s+/g, " ")));
if (process.env.SCREENSHOT) await page.screenshot({ path: process.env.SCREENSHOT, fullPage: true });

await browser.close();
if (errors.length) throw new Error(`JavaScript errors:\n${errors.join("\n")}`);
console.log("web page: ok");
