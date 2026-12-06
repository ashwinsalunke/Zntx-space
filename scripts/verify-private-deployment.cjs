const assert = require("node:assert/strict");
const { randomUUID } = require("node:crypto");
const { execFileSync } = require("node:child_process");
const { readFile } = require("node:fs/promises");
const { chromium } = require("playwright");
const { setTimeout: delay } = require("node:timers/promises");

const origin = new URL(process.argv[2] || "https://localhost:5467");
const mail = new URL(process.argv[3] || "http://127.0.0.1:58024");
assert.ok(["localhost", "127.0.0.1"].includes(origin.hostname) && origin.protocol === "https:");
assert.ok(["localhost", "127.0.0.1"].includes(mail.hostname) && mail.protocol === "http:");
const coordinator = "coordinator@example.test";
const alice = "beta-" + randomUUID().slice(0, 8) + "@example.test";
const bob = "beta-" + randomUUID().slice(0, 8) + "@example.test";

async function inbox() {
  const response = await fetch(new URL("/api/v1/messages", mail), { signal: AbortSignal.timeout(2500) });
  return (await response.json()).messages;
}

async function codeFor(address, subject, previous) {
  for (let i = 0; i < 35; i++) {
    const item = (await inbox()).find(row => !previous.has(row.ID) && row.To.some(contact => contact.Address === address)
      && (!subject || row.Subject.includes(subject)));
    if (item) {
      const response = await fetch(new URL("/api/v1/message/" + item.ID, mail), { signal: AbortSignal.timeout(2500) });
      const packet = await response.json();
      const match = packet.HTML?.match(/<strong>\s*([0-9]{6})\s*<\/strong>/i);
      if (match) return match[1];
    }
    await delay(350);
  }
  throw Error("The disposable inbox did not receive an expected beta email.");
}

async function reportArchive(blob, mustInclude, mustExclude) {
  const result = execFileSync("python3", ["-c", `
import io,sys,zipfile
with zipfile.ZipFile(io.BytesIO(sys.stdin.buffer.read())) as archive:
 assert archive.testzip() is None
 data=b"".join(archive.read(name) for name in archive.namelist() if name.endswith(".json"))
 assert sys.argv[1].encode() in data and sys.argv[2].encode() not in data
 assert any("/originals/" in name for name in archive.namelist())
`, mustInclude, mustExclude], { input: blob });
  assert.ok(!result.length);
}

async function verify() {
  const browser = await chromium.launch({ channel: "chrome" });
  const context = () => browser.newContext({ ignoreHTTPSErrors: true, reducedMotion: "reduce", viewport: { width: 1360, height: 950 } });
  const admin = await context(), first = await context(), second = await context();
  const release = process.env.BETA_RELEASE_CHECKS === "1";
  const expirySeconds = Number(process.env.BETA_FIXTURE_OTP_SECONDS || 60);
  const ap = await admin.newPage(), p = await first.newPage(), q = await second.newPage();
  const errors = [];
  for (const page of [ap, p, q]) page.on("pageerror", error => errors.push(error.message));
  const at = path => new URL(path, origin).href;
  const call = (ctx, path, method = "GET", data, headers = {}) => ctx.request.fetch(at(path), {
    method, data, headers: { Origin: origin.origin, ...headers },
  });
  const button = (page, name) => page.getByRole("button", { name, exact: true });
  const link = (page, name) => page.getByRole("link", { name, exact: true });
  async function signIn(page, email, mode, send = false) {
    await page.goto(at("/"));
    await page.getByRole("heading", { name: "Sign in to the private beta" }).waitFor();
    await page.getByLabel("Email address").fill(email);
    const previous = new Set(send ? (await inbox()).map(message => message.ID) : []);
    if (send) await button(page, "Email me a code").click();
    const code = await codeFor(email, mode, previous);
    await page.getByLabel("Email code").fill(code);
    await button(page, "Sign in").click();
    await link(page, "Beta account").waitFor();
    return code;
  }

  try {
    assert.equal((await call(first, "/api/config")).status(), 401);
    assert.equal((await call(first, "/api/discovery/search?q=practice")).status(), 401);
    assert.equal((await call(first, "/internal/v1/europe-pmc", "POST", { query: "test" })).status(), 404);
    const readiness = await call(first, "/readyz");
    assert.equal(readiness.status(), 200);
    if (release) {
      const headers = readiness.headers();
      assert.match(headers["strict-transport-security"], /max-age=/);
      assert.equal(headers["x-content-type-options"], "nosniff");
      assert.equal(headers["cross-origin-opener-policy"], "same-origin");
      assert.match(headers["permissions-policy"], /payment=\(\)/);
      const preflight = await call(first, "/api/beta/verify", "OPTIONS", undefined, {
        Origin: "https://another.example.test", "Access-Control-Request-Method": "POST",
      });
      assert.equal(preflight.status(), 403);
      assert.equal(preflight.headers()["access-control-allow-origin"], undefined);
    }
    const existing = process.env.RETURNING_BETA_OPERATOR === "1";
    await signIn(ap, coordinator, existing ? "sign-in" : "invitation", existing);
    const auth = (await admin.cookies()).find(cookie => cookie.name === "__Host-scrapetx-beta");
    assert.ok(auth?.httpOnly && auth?.secure && auth?.sameSite === "Strict");
    await ap.goto(at("/beta/admin"));
    await ap.getByRole("heading", { name: "Invitations", exact: true }).waitFor();
    for (const email of [alice, bob]) {
      await ap.getByLabel("Researcher email").fill(email);
      await button(ap, "Send invitation").click();
      await ap.getByRole("status").filter({ hasText: "Invitation sent." }).waitFor();
      await ap.locator(".beta-admin-list li").filter({ hasText: email }).waitFor();
    }
    const firstCode = await signIn(p, alice, "invitation");
    await signIn(q, bob, "invitation");
    assert.equal((await call(first, "/api/beta/admin/status")).status(), 403);
    console.log("PASS: real Supabase invitation emails, verified sign-in, secure cookie, and administrator boundaries.");

    let expiredInvite;
    if (release) {
      const outsider = await context();
      assert.equal((await call(outsider, "/api/beta/verify", "POST", { email: alice, code: firstCode })).status(), 401);
      assert.equal((await call(outsider, "/internal/v1/beta/operations")).status(), 404);
      const unenrolled = { email: "no-invite-" + randomUUID().slice(0, 8) + "@example.test" };
      for (let i = 0; i < 3; i++) assert.equal((await call(outsider, "/api/beta/code", "POST", unenrolled)).status(), 200);
      assert.equal((await call(outsider, "/api/beta/code", "POST", unenrolled)).status(), 429);
      const email = "expire-" + randomUUID().slice(0, 8) + "@example.test";
      assert.equal((await call(admin, "/api/beta/admin/invitations", "POST", { email })).status(), 200);
      const code = await codeFor(email, "invitation", new Set());
      expiredInvite = { outsider, email, code, due: Date.now() + (expirySeconds + 3) * 1000 };
    }

    const project = randomUUID();
    const projectPath = "/api/records/projects/" + project;
    const ownRecord = "Alice synthetic release study";
    const otherRecord = "Bob independent synthetic record";
    assert.equal((await call(first, projectPath, "PUT", { type: "research-project", title: ownRecord })).status(), 200);
    assert.equal((await call(second, projectPath)).status(), 404);
    assert.equal((await call(admin, projectPath)).status(), 404);
    assert.equal((await call(second, projectPath, "PUT", { type: "research-project", title: otherRecord })).status(), 200);
    assert.equal((await (await call(first, projectPath)).json()).title, ownRecord);
    if (release) {
      const oversized = await call(first, projectPath, "PUT", Buffer.alloc(13 * 1024 * 1024), {"Content-Type": "application/octet-stream"});
      assert.equal(oversized.status(), 413);
      console.log("PASS: HTTPS headers, foreign preflights, code throttling and request-size limits.");
    }
    if (process.env.BETA_PROFILE === "1") {
      for (const concurrency of [1, 4]) {
        const elapsed = [];
        for (let window = 0; window < 6; window++) {
          await Promise.all(Array.from({ length: concurrency }, async () => {
            const started = performance.now();
            const response = await call(first, projectPath);
            assert.equal((await response.json()).title, ownRecord);
            elapsed.push(performance.now() - started);
          }));
        }
        elapsed.sort((a, b) => a - b);
        const percentile = value => Number(elapsed[Math.ceil(elapsed.length * value) - 1].toFixed(1));
        console.log("RESOURCE SAMPLE " + JSON.stringify({ operation: "HTTPS saved record read", concurrency,
          requests: elapsed.length, p50Ms: percentile(.5), p95Ms: percentile(.95) }));
      }
    }
    const docResponse = await call(first, "/api/scientific/documents", "POST", {
      authorized: true, files: [{ name: "training.csv", data: Buffer.from("time_min,signal\n1,3\n2,6\n").toString("base64") }],
    }, { "Content-Type": "application/vnd.scrapetx.scientific+json", "X-Research-Project": project });
    assert.ok(docResponse.ok(), "Upload returned " + docResponse.status() + " " + (docResponse.ok() ? "" : await docResponse.text()));
    const id = (await docResponse.json()).id;
    let completed;
    for (let i = 0; i < 40; i++) {
      const job = await call(first, "/api/scientific/jobs/" + id, "GET", undefined, { "X-Research-Project": project });
      const detail = await job.json();
      if (detail.status === "failed") throw Error(detail.error);
      if (detail.status === "completed") { completed = detail; break; }
      await delay(650);
    }
    assert.ok(completed, "The synthetic document did not complete");
    const asset = "/api/scientific/jobs/" + id + "/files/file-1";
    assert.match(await (await call(first, asset, "GET", undefined, { "X-Research-Project": project })).text(), /1,3/);
    assert.equal((await call(admin, asset, "GET", undefined, { "X-Research-Project": project })).status(), 404);
    assert.equal((await call(second, asset, "GET", undefined, { "X-Research-Project": project })).status(), 404);
    const archive = await call(first, "/api/beta/account/export");
    assert.ok(archive.ok());
    await reportArchive(await archive.body(), ownRecord, otherRecord);
    assert.equal((await call(first, projectPath, "PUT", {}, { Origin: "https://another.example.test" })).status(), 403);
    console.log("PASS: server-selected workspaces, private originals, account archive, and same-origin writes.");

    await p.goto(at("/getting-started"));
    for (const kind of ["literature", "formulation", "chemistry"]) {
      await button(p, "Try " + kind + " demo").click();
      await button(p, "Build practice project").click();
      const failure = p.locator(".beta-welcome .beta-error");
      await button(p, "Reset demo").or(failure).first().waitFor({ timeout: 60_000 });
      assert.deepEqual(await failure.allTextContents(), []);
      await button(p, "Return to my workspace").click();
      await link(p, "Start a project").waitFor();
    }
    assert.equal((await (await call(first, projectPath)).json()).title, ownRecord);
    console.log("PASS: all three authenticated practice projects through the HTTPS edge and private compatibility service.");

    assert.equal((await call(admin, "/api/beta/admin/limits", "PUT", { fileBytes: 4, dockingDaily: 0 })).status(), 200);
    const rejected = await call(first, "/api/scientific/documents", "POST", {
      authorized: true, files: [{ name: "large.csv", data: "Y29udGVudA==" }],
    }, { "Content-Type": "application/vnd.scrapetx.scientific+json", "X-Research-Project": project });
    assert.equal(rejected.status(), 413);
    assert.equal((await call(first, "/api/docking/jobs", "POST", {})).status(), 429);
    assert.equal((await call(admin, "/api/beta/admin/limits", "PUT", { fileBytes: 6291456, dockingDaily: 3 })).status(), 200);

    let restoreFile;
    if (release) {
      const old = (await (await call(first, "/api/beta/usage")).json()).counts.uploadsDaily || 0;
      assert.equal((await call(admin, "/api/beta/admin/limits", "PUT", { uploadsDaily: old + 1 })).status(), 200);
      const uploads = await Promise.all(Array.from({ length: 4 }, (_, index) =>
        call(first, "/api/scientific/documents", "POST", {
          authorized: true, files: [{ name: "limit-" + index + ".csv", data: Buffer.from("item,count\na," + index + "\n").toString("base64") }],
        }, { "Content-Type": "application/vnd.scrapetx.scientific+json", "X-Research-Project": project })));
      assert.equal(uploads.filter(result => result.ok()).length, 1);
      assert.equal(uploads.filter(result => result.status() === 429).length, 3);
      assert.equal((await call(admin, "/api/beta/admin/limits", "PUT", { uploadsDaily: 20 })).status(), 200);
      const response = await call(second, "/api/scientific/documents", "POST", {
        authorized: true, files: [{ name: "restore.csv", data: Buffer.from("day,signal\n2,14\n").toString("base64") }],
      }, { "Content-Type": "application/vnd.scrapetx.scientific+json", "X-Research-Project": project });
      assert.ok(response.ok());
      const {id: backupJob} = await response.json();
      restoreFile = "/api/scientific/jobs/" + backupJob + "/files/file-1";
      let verified;
      for (let i = 0; i < 32; i++) {
        const result = await call(second, restoreFile, "GET", undefined, {"X-Research-Project": project});
        if (result.ok()) { verified = await result.text(); break; }
        await delay(350);
      }
      assert.match(verified || "", /2,14/);
      console.log("PASS: concurrent HTTPS upload requests could not overspend the account quota.");
    }

    const bobAccount = (await (await call(second, "/api/beta/session")).json()).account;
    assert.equal((await call(admin, "/api/beta/admin/accounts", "PATCH", { id: bobAccount.id, status: "disabled" })).status(), 200);
    assert.equal((await call(second, projectPath)).status(), 401);
    assert.equal((await call(admin, "/api/beta/admin/accounts", "PATCH", { id: bobAccount.id, status: "active" })).status(), 200);
    await q.setViewportSize({ width: 375, height: 820 });
    await signIn(q, bob, "sign-in", true);
    assert.equal(await q.evaluate(() => document.documentElement.scrollWidth > innerWidth), false);
    await q.goto(at("/beta/account"));
    const otherTab = await second.newPage();
    await otherTab.goto(at("/beta/account"));
    await otherTab.getByRole("heading", { name: "Signed in as" }).waitFor();
    if (release && process.env.BETA_RECOVERY_FIXTURE_PATH) {
      require("node:fs").writeFileSync(process.env.BETA_RECOVERY_FIXTURE_PATH, JSON.stringify({
        bob, account: bobAccount.id, project, title: otherRecord, file: restoreFile,
        session: auth.value,
      }) + "\n", { mode: 0o600 });
    }
    await button(q, "Sign out").click();
    await q.getByRole("heading", {name: "Sign in to the private beta"}).waitFor();
    await otherTab.getByRole("heading", {name: "Sign in to the private beta"}).waitFor();
    assert.equal((await call(second, projectPath)).status(), 401);
    const aliceAccount = (await (await call(first, "/api/beta/session")).json()).account;
    assert.equal((await call(first, "/api/beta/account", "DELETE", { confirm: alice })).status(), 202);
    assert.equal((await call(first, projectPath)).status(), 401);
    assert.deepEqual(errors, []);
    console.log("PASS: file and docking caps, immediate account disable, returning email sign-in, mobile layout, logout, and queued deletion.");
    if (process.env.BETA_PURGE_FIXTURE_PATH) {
      require("node:fs").writeFileSync(process.env.BETA_PURGE_FIXTURE_PATH, aliceAccount.id + "\n", { mode: 0o600 });
    }
    if (expiredInvite) {
      const { due, outsider, email, code } = expiredInvite;
      await delay(Math.max(0, due - Date.now()));
      assert.equal((await call(outsider, "/api/beta/verify", "POST", { email, code })).status(), 401);
      assert.equal((await (await call(outsider, "/api/beta/session")).json()).account, null);
      console.log("PASS: used and expired invitation codes were rejected through the HTTPS app.");
    }
  } finally {
    await browser.close();
  }
}

verify().catch(error => { console.error(error); process.exitCode = 1; });
