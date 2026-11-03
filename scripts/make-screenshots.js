// Screenshots for the README, taken from the static demo page (docs/demo/index.html).
//   python3 scripts/build-demo-site.py && node scripts/make-screenshots.js
// Needs Playwright (npm i -D playwright). Not part of the app; only for refreshing docs/img.
const { chromium } = require("playwright");
const path = require("path");
const url = "file://" + path.resolve(__dirname, "../docs/demo/index.html");
const out = path.resolve(__dirname, "../docs/img");
(async () => {
  const b = await chromium.launch();
  const errs = [];
  const shot = async (p, name, full = true) => p.screenshot({ path: `${out}/${name}.png`, fullPage: full });
  let p = await b.newPage({ viewport: { width: 1280, height: 860 } });
  p.on("pageerror", e => errs.push(String(e)));
  await p.goto(url); await p.waitForSelector("#steps-home .step"); await p.waitForTimeout(400);
  await shot(p, "home");
  await p.click("#tab-invest"); await p.waitForTimeout(400); await shot(p, "invest");
  await p.click("#tab-spend"); await p.waitForTimeout(500); await shot(p, "spend");
  await p.click("#tab-home"); await p.click("#open-chat"); await p.waitForTimeout(400); await shot(p, "chat", false);
  await p.close();
  p = await b.newPage({ viewport: { width: 1280, height: 860 }, colorScheme: "dark" });
  await p.goto(url); await p.waitForSelector("#steps-home .step"); await p.waitForTimeout(400);
  await shot(p, "home-dark", false);
  await p.close();
  p = await b.newPage({ viewport: { width: 390, height: 800 }, isMobile: true });
  await p.goto(url); await p.waitForSelector("#steps-home .step"); await p.waitForTimeout(400);
  await shot(p, "home-phone", false);
  console.log("errors:", JSON.stringify(errs));
  await b.close();
})();
