const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const { readFile } = require("node:fs/promises");
const { chromium } = require("playwright");

const port = Number(process.argv[2]);
assert.ok(Number.isInteger(port) && port >= 1024 && port <= 65535, "Pass the port of a disposable loopback stack.");
const origin = "http://127.0.0.1:" + port;

async function verify() {
  const browser = await chromium.launch({ channel: "chrome" });
  try {
    const page = await browser.newPage({ reducedMotion: "reduce", viewport: { width: 1320, height: 900 } });
    const errors = [];
    const feedbackRequests = [];
    let checkingFeedback = false;
    page.on("pageerror", error => errors.push(error.message));
    page.on("request", request => {
      if (checkingFeedback && request.method() !== "GET") feedbackRequests.push(request.method());
    });
    const link = name => page.getByRole("link", { name, exact: true });
    const button = name => page.getByRole("button", { name, exact: true });
    const heading = name => page.getByRole("heading", { name, exact: true });
    const welcome = origin + "/getting-started";
    const returnToWorkspace = async () => {
      await button("Return to my workspace").click();
      await link("Start a project").waitFor();
    };
    async function download(clickable) {
      const event = page.waitForEvent("download");
      await clickable.click();
      const file = await event;
      assert.equal(await file.failure(), null);
      return readFile(await file.path());
    }
    async function api(path, workspace, project, options = {}) {
      return page.request.fetch(origin + path, {
        ...options,
        headers: { "X-Workspace-Token": workspace, ...(project && { "X-Research-Project": project }), ...options.headers },
      });
    }
    function currentCopy() {
      return page.evaluate(() => {
        const state = JSON.parse(sessionStorage.getItem("scrapetx-practice-v1"));
        return state.runs.find(run => run.project === state.active);
      });
    }
    async function build() {
      await button("Build practice project").click();
      const finished = button("Reset demo");
      const failure = page.locator(".beta-welcome .beta-error");
      await finished.or(failure).first().waitFor({ timeout: 45_000 });
      assert.deepEqual(await failure.allTextContents(), []);
      return currentCopy();
    }

    await page.goto(welcome);
    await heading("Get started with ScrapeTx").waitFor();
    const owner = await page.evaluate(() => localStorage.getItem("zntx-workspace-token"));
    assert.match(owner, /^[a-f0-9]{64}$/);
    const project = randomUUID();
    const projectPath = "/api/records/projects/" + project;
    const saved = await api(projectPath, owner, null, { method: "PUT", data: { type: "research-project", title: "Independent researcher fixture" } });
    assert.ok(saved.ok());

    let started = Date.now();
    await button("Try literature demo").click();
    const literature = await build();
    assert.equal(await page.evaluate(({ workspace }) => Object.keys(localStorage).some(key =>
      key.includes(workspace) || localStorage.getItem(key).includes(workspace)), literature), false);
    await link("Open literature report").click();
    await page.getByText("Abstract results (excerpt)", { exact: true }).click();
    await button("Section source").waitFor();
    const report = JSON.parse(await download(button("Export JSON")));
    assert.deepEqual(report.documents.map(entry => entry.result.source.doi).sort(),
      ["10.1186/s13643-020-01542-z", "10.1371/journal.pmed.1003583"]);
    assert.equal(report.job.projectId, literature.project);
    const { id, result } = report.documents[0];
    const file = "/api/scientific/jobs/" + id + "/files/" + result.source.fileId;
    assert.match(await (await api(file, literature.workspace, literature.project)).text(), /article-title/);
    assert.equal((await api(file, owner, literature.project)).status(), 404);
    assert.equal((await api(projectPath, literature.workspace)).status(), 404);
    await page.goto(welcome);
    await link("Review evidence").click();
    const study = page.getByRole("row", { name: /^PRISMA-S:/ });
    await study.getByRole("button", { name: "Evidence", exact: true }).click();
    const evidence = page.getByRole("dialog", { name: "Source evidence" });
    assert.match(await evidence.locator("blockquote").textContent(), /16 reporting items/);
    assert.equal(await evidence.getByRole("link", { name: "Original source" }).getAttribute("href"), "https://doi.org/10.1186/s13643-020-01542-z");
    await page.keyboard.press("Escape");
    const analysis = JSON.parse(await download(button("Export analysis")));
    assert.equal(analysis.result.search.activity.length, 0);
    assert.equal(analysis.usage.length, 0);
    console.log("PASS: literature evidence, provider-free analysis, scoped source file and report exports (" + (Date.now() - started) + " ms).");

    await page.goto(welcome);
    await button("Reset demo").click();
    const reset = await build();
    assert.notEqual(reset.project, literature.project);
    assert.notEqual(reset.workspace, literature.workspace);
    assert.equal((await api(file, reset.workspace, literature.project)).status(), 404);
    await returnToWorkspace();
    assert.ok((await api(projectPath, owner)).ok());
    await page.getByText("Earlier practice copies", { exact: false }).first().click();
    await page.getByRole("button", { name: /^From papers to evidence/ }).last().click();
    await link("Open literature report").waitFor();
    assert.equal((await currentCopy()).project, literature.project);
    await returnToWorkspace();

    started = Date.now();
    await button("Try formulation demo").click();
    await build();
    await link("Open formulation").click();
    const ingredients = page.getByRole("row", { name: /Inert optical tracer/ });
    await ingredients.waitFor();
    assert.deepEqual(await ingredients.getByRole("cell").allTextContents(), ["Active ingredient", "2000 mg", "10"]);
    assert.deepEqual(await page.getByRole("row", { name: /Reference beads/ }).getByRole("cell").allTextContents(), ["Excipient", "18 g", "90"]);
    await page.goto(welcome);
    await link("Open statistics").click();
    const rate = page.getByRole("row", { name: /Zero-order rate/ });
    assert.equal(await rate.getByRole("cell").first().textContent(), "4 %/min");
    await button("Evidence for Zero-order rate").click();
    await page.getByText("synthetic-release.csv · line 2", { exact: true }).waitFor();
    const archive = await download(button("Export analysis ZIP"));
    assert.equal(archive.subarray(0, 2).toString(), "PK");
    assert.ok(archive.includes(Buffer.from("manifest.json")));
    await returnToWorkspace();
    console.log("PASS: formulation mass balance, release fit, original row and analysis archive (" + (Date.now() - started) + " ms).");

    started = Date.now();
    await button("Try chemistry demo").click();
    await build();
    await link("Compare structures").click();
    await page.getByRole("img", { name: "RDKit 2D depiction of Caffeine" }).waitFor();
    await page.getByRole("img", { name: "RDKit 2D depiction of Theobromine" }).waitFor();
    const structures = JSON.parse(await download(button("Export JSON"))).molecules;
    assert.deepEqual(Object.fromEntries(structures.map(item => [item.title, item.result.formula])), {
      Caffeine: "C8H10N4O2", Theobromine: "C7H8N4O2",
    });
    assert.deepEqual(Object.fromEntries(structures.map(item => [item.title, item.result.inchiKey])), {
      Caffeine: "RYYVLZVUVIJVGH-UHFFFAOYSA-N", Theobromine: "YAPQBXQYLJRXSA-UHFFFAOYSA-N",
    });
    await page.goto(welcome);
    await link("Explore knowledge graph").click();
    await page.getByPlaceholder("Search names, aliases or identifiers").fill("Caffeine");
    await button("Search").click();
    const caffeine = page.getByRole("region", { name: "Entity search results" }).getByRole("button", { name: /^Caffeine/ });
    await caffeine.click();
    const relationships = page.getByRole("region", { name: "Visible relationships" });
    await relationships.getByRole("button", { name: /Caffeine.*Methylxanthines/ }).click();
    const edge = page.getByRole("region", { name: "Relationship evidence" });
    await edge.getByRole("heading", { name: "Relationship evidence" }).waitFor();
    assert.match(await edge.getByRole("link", { name: "Original record" }).getAttribute("href"), /PMC6273298/);
    const graph = JSON.parse(await download(button("Export graph JSON")));
    const compounds = graph.nodes.filter(node => node.attributes.structureJobId);
    assert.deepEqual(compounds.map(node => node.label).sort(), ["Caffeine", "Theobromine"]);
    assert.deepEqual(graph.relationships.filter(edge => edge.predicate === "chemical-class" && edge.evidence.length > 0)
      .map(edge => edge.subject).sort(), compounds.map(node => node.id).sort());
    await returnToWorkspace();
    console.log("PASS: distinct RDKit structures, original graph evidence and exported relationships (" + (Date.now() - started) + " ms).");

    await page.setViewportSize({ width: 375, height: 820 });
    checkingFeedback = true;
    await page.getByLabel("Category").selectOption("citation");
    await page.getByLabel("Satisfaction (optional)").selectOption("4");
    await page.getByLabel("What happened?").fill("The sample citation links to the original paper.");
    await button("Save feedback locally").click();
    await page.getByText("Feedback saved in this browser.").waitFor();
    await page.reload();
    const shared = JSON.parse(await download(button("Download feedback")));
    assert.deepEqual(Object.keys(shared.feedback[0]).sort(), ["category", "createdAt", "message", "rating"]);
    assert.equal(shared.feedback[0].category, "citation");
    await page.getByText("Saved feedback (1)", { exact: true }).click();
    await button("Remove feedback 1").click();
    await page.getByText("Feedback removed from this browser.").waitFor();
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    assert.deepEqual(feedbackRequests, []);
    checkingFeedback = false;
    const deleted = await api(projectPath, owner, null, { method: "DELETE" });
    assert.ok(deleted.ok());
    assert.equal((await api(projectPath, owner)).status(), 404);
    assert.ok((await api(file, literature.workspace, literature.project)).ok());
    await page.route("**/api/scientific/documents", route => route.fulfill({
      status: 504, json: { error: "Europe PMC stalled and PubMed Central also reached its retrieval deadline." },
    }));
    await page.goto(origin + "/scientific-report?pmcid=PMC6273298");
    await button("Process source").click();
    assert.match(await link("Open PubMed Central record").getAttribute("href"), /PMC6273298/);
    await button("Upload authorized XML or PDF").click();
    assert.equal(await page.getByLabel(/I have permission to process and store/).isChecked(), false);
    assert.equal(await button("Process source").isEnabled(), false);
    assert.deepEqual(errors, []);
    console.log("PASS: isolated reset and deletion, mobile feedback, and a lawful full-text failure path.");
  } finally {
    await browser.close();
  }
}
verify().catch(error => { console.error(error); process.exitCode = 1; });
