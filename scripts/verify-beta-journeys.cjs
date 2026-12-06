const assert = require("node:assert/strict");
const { readFile } = require("node:fs/promises");
const { join } = require("node:path");
const { chromium } = require("playwright");

const port = Number(process.argv[2]);
assert.ok(Number.isInteger(port) && port >= 1024 && port <= 65535, "Pass the port of the disposable local beta server.");
const origin = "http://127.0.0.1:" + port;
const fixtures = join(__dirname, "../fixtures/scientific");

async function download(page, name) {
  const events = page.waitForEvent("download");
  await page.getByRole("button", { name, exact: true }).click();
  const file = await events;
  assert.equal(await file.failure(), null);
  return readFile(await file.path());
}

async function verify() {
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    const page = await browser.newPage({ reducedMotion: "reduce", viewport: { width: 1280, height: 900 } });
    page.setDefaultTimeout(18_000);
    const errors = [];
    page.on("pageerror", error => errors.push(error.message));
    const heading = name => page.getByRole("heading", { name, exact: true });
    const button = name => page.getByRole("button", { name, exact: true });
    const tab = name => page.getByRole("tab", { name, exact: true });

    await page.goto(origin + "/projects?new=1");
    await button("Calibration data").click();
    const example = page.locator("#project-question");
    assert.match(await example.inputValue(), /absorbance/);
    assert.ok(await example.evaluate(input => input === document.activeElement));
    await page.getByLabel("Project name").fill("Beta optical calibration");
    await button("Create project").click();
    await heading("Beta optical calibration").waitFor();
    await page.getByRole("link", { name: "Open laboratory", exact: true }).click();
    await page.getByLabel("Display name").fill("Beta researcher");
    await button("Create laboratory identity").click();
    await page.getByRole("link", { name: "New protocol", exact: true }).waitFor();
    console.log("PASS: project example, keyboard focus, persistent project and laboratory entry.");

    await page.goto(origin + "/scientific-report");
    await page.getByLabel("Source files").setInputFiles([
      join(fixtures, "optical-standards.xml"), join(fixtures, "calibration.csv"),
    ]);
    assert.equal(await button("Process source").isEnabled(), false);
    await page.getByLabel(/I have permission to process and store/).check();
    await button("Process source").click();
    await button("Export JSON").waitFor();
    const doc = JSON.parse(await download(page, "Export JSON"));
    assert.ok(doc.measurements.length > 0);

    await page.getByRole("link", { name: "Scientific Report workspace" }).click();
    await page.getByText("Calculate a molecular structure", { exact: true }).click();
    await page.getByLabel("SMILES", { exact: true }).fill("CCO");
    await page.getByLabel("Label (optional)").fill("Beta ethanol");
    await button("Calculate structure").click();
    await page.getByRole("img", { name: "RDKit 2D depiction of Beta ethanol" }).waitFor();
    await page.getByRole("link", { name: "Scientific Report workspace" }).click();
    await page.getByLabel("Report title").fill("Beta evidence report");
    await page.getByRole("group", { name: /Processed sources/ }).getByRole("checkbox").first().check();
    await page.getByRole("group", { name: /Molecular calculations/ }).getByRole("checkbox", { name: "Beta ethanol" }).check();
    await button("Create report").click();
    await button("Export JSON").waitFor();
    await tab("Overview").focus();
    await page.keyboard.press("ArrowRight");
    await page.getByRole("tab", { name: "Research intelligence", selected: true }).waitFor();
    assert.ok(await tab("Research intelligence").evaluate(node => node === document.activeElement));
    await tab("Chemistry").click();
    await page.getByRole("img", { name: "RDKit 2D depiction of Beta ethanol" }).waitFor();
    console.log("PASS: authorized source upload, calculation, linked report and keyboard tabs.");

    await tab("Statistics").click();
    await page.getByLabel("Dataset file").setInputFiles({
      name: "readings.csv", mimeType: "text/csv", buffer: Buffer.from("value,unit\n1,AU\n2,AU\n3,AU\n"),
    });
    assert.equal(await button("Add dataset").isEnabled(), false);
    await page.getByLabel(/I have permission to store and analyze/).check();
    await button("Add dataset").click();
    await button("Run analysis").click();
    await heading("Descriptive statistics").waitFor();
    await page.getByRole("button", { name: /^Evidence for .+ · Mean$/ }).click();
    await page.getByText("readings.csv · line 2", { exact: true }).waitFor();
    await button("Close evidence").click();
    assert.equal((await download(page, "Export analysis ZIP")).subarray(0, 2).toString(), "PK");
    const report = page.url();
    await page.reload();
    await page.getByText("Saved analyses", { exact: true }).waitFor();
    assert.equal(page.url(), report);
    console.log("PASS: dataset consent, deterministic statistics, original row, ZIP and report reopening.");

    await page.getByRole("link", { name: "Start research session" }).click();
    await page.getByLabel("Research question", { exact: true }).fill("What do the calibration observations show?");
    await button("Preview research plan").click();
    await heading("Proposed research plan").waitFor();
    assert.equal(await button("Run research session").isEnabled(), false);
    await page.getByLabel("Approve this research plan", { exact: true }).check();
    await button("Run research session").click();
    await heading("Research output").waitFor();
    const session = JSON.parse(await download(page, "JSON"));
    assert.equal(session.usage.modelRequests, 0);
    assert.ok(session.statements.length && session.statements.every(item =>
      session.evidence.some(source => source.id === item.evidenceId)));
    assert.ok(session.evidence.every(source => !source.quote || source.licenseUrl));
    assert.match((await download(page, "Markdown")).toString(), /Evidence-backed results/);
    assert.equal((await download(page, "DOCX")).subarray(0, 2).toString(), "PK");
    await page.setViewportSize({ width: 375, height: 812 });
    await tab("Evidence").click();
    await button("Inspect evidence").first().click();
    await page.getByRole("dialog").waitFor();
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 3));
    await page.keyboard.press("Escape");
    await page.getByRole("dialog").waitFor({ state: "hidden" });
    await tab("Verification").click();
    await heading("Scientific verification").waitFor();
    await page.reload();
    await heading("Research output").waitFor();
    console.log("PASS: offline plan approval, linked evidence, mobile inspector, export and session reopening.");
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
}

verify().catch(error => { console.error(error); process.exitCode = 1; });
