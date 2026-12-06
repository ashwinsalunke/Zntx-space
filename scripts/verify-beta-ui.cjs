const { chromium } = require("playwright");
const { readFileSync } = require("node:fs");

async function audit() {
  const browser = await chromium.launch({ channel: "chrome" });
  const extraRoutes = ["/projects?new=1", "/projects/screening", "/scientific-report?workspace=sessions",
    "/sources/beta-missing", "/chat/beta-missing", "/notebooks/beta-missing"];
  const routes = new Set(["/", ...extraRoutes, ...readFileSync("src/App.jsx", "utf8").match(/"\/[a-z-]+"/g).map(JSON.parse)]);
  function fail(...details) {
    console.error(...details);
    process.exitCode = 1;
  }
  try {
    const page = await browser.newPage({ reducedMotion: "reduce" });
    page.on("pageerror", e => fail(e.message));
    for (const route of routes) {
      const response = await page.goto("http://127.0.0.1:" + Number(process.argv[2]) + route);
      if (!response.ok()) fail(route, response.status());
      await page.locator("main").first().waitFor();
      await page.evaluate(() => document.fonts.ready.then(() => true));
      await page.evaluate(readFileSync(require.resolve("axe-core"), "utf8"));
      for (const width of [320, 375, 768, 1024, 1440, 1920]) {
        await page.setViewportSize({ width, height: 900 });
        await page.waitForTimeout(100);
        const clipped = await page.evaluate(() => [...document.querySelectorAll("body,main,section,form,button")]
          .filter(x => x.clientWidth && x.scrollWidth > x.clientWidth + 3 &&
            !["auto", "scroll"].includes(getComputedStyle(x).overflowX))
          .map(x => x.className || x.tagName));
        if (clipped.length) fail(route, width, clipped);
        if (width === 320 || width === 1920) {
          const violations = await page.evaluate(async () =>
            (await axe.run({ runOnly: ["wcag2a", "wcag2aa", "wcag21aa"] })).violations
              .map(v => [v.id, v.nodes.map(n => n.target.join(" "))]));
          if (violations.length) fail(route, width, violations);
        }
      }
    }
    console.log("Audited", routes.size, "routes");
  } finally {
    await browser.close();
  }
}
audit().catch(e => { console.error(e); process.exitCode = 1; });
