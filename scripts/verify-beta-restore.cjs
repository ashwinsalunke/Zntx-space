// Verify a coordinated restore with the synthetic two-account browser fixture.
const assert = require("node:assert/strict");
const { readFileSync } = require("node:fs");
const { setTimeout: delay } = require("node:timers/promises");

const [originArgument, mailArgument, fixturePath] = process.argv.slice(2);
const origin = new URL(originArgument);
const mail = new URL(mailArgument);
assert.ok(["localhost", "127.0.0.1"].includes(origin.hostname) && origin.protocol === "https:");
assert.ok(["localhost", "127.0.0.1"].includes(mail.hostname) && mail.protocol === "http:");
const fixture = JSON.parse(readFileSync(fixturePath));
assert.match(fixture.bob, /^beta-[a-f0-9]{8}@example\.test$/);
assert.match(fixture.session, /^[a-f0-9]{64}$/);

const cookieName = "__Host-scrapetx-beta";
const fetchApp = (path, { method = "GET", data, cookie, project } = {}) =>
  fetch(new URL(path, origin), {
    method,
    body: data ? JSON.stringify(data) : undefined,
    headers: {
      Origin: origin.origin,
      "Content-Type": "application/json",
      ...(cookie ? { Cookie: cookie } : {}),
      ...(project ? { "X-Research-Project": project } : {}),
    },
    signal: AbortSignal.timeout(5000),
  });

async function readCode(previous) {
  for (let i = 0; i < 30; i++) {
    const latest = (await (await fetch(new URL("/api/v1/messages", mail))).json()).messages;
    const match = latest.find(record => !previous.has(record.ID) && record.To.some(person => person.Address === fixture.bob));
    if (match) {
      const detail = await (await fetch(new URL("/api/v1/message/" + match.ID, mail))).json();
      const code = detail.HTML?.match(/<strong>\s*([0-9]{6})\s*<\/strong>/i);
      if (code) return code[1];
    }
    await delay(350);
  }
  throw Error("The restored test account did not receive a fresh code.");
}

async function verify() {
  const record = "/api/records/projects/" + fixture.project;
  assert.equal((await fetchApp("/readyz")).status, 200);
  assert.equal((await fetchApp(record, { cookie: cookieName + "=" + fixture.session })).status, 401);
  assert.equal((await fetchApp(fixture.file, { project: fixture.project })).status, 401);
  const previous = new Set((await (await fetch(new URL("/api/v1/messages", mail))).json()).messages.map(item => item.ID));
  const request = await fetchApp("/api/beta/code", { method: "POST", data: { email: fixture.bob } });
  assert.equal(request.status, 200);
  const verified = await fetchApp("/api/beta/verify", { method: "POST", data: { email: fixture.bob, code: await readCode(previous) } });
  assert.equal(verified.status, 200);
  const cookie = verified.headers.getSetCookie()[0].split(";")[0];
  assert.ok(cookie.startsWith(cookieName + "="));
  const { account } = await (await fetchApp("/api/beta/session", { cookie })).json();
  assert.equal(account.id, fixture.account);
  const project = await fetchApp(record, { cookie });
  assert.equal((await project.json()).title, fixture.title);
  const source = await fetchApp(fixture.file, { cookie, project: fixture.project });
  assert.equal(source.status, 200);
  assert.match(await source.text(), /2,14/);
  console.log("PASS: fresh verified sign-in reopened the restored researcher record and original file. Prior sessions stayed revoked.");
}

verify().catch(error => { console.error(error.message); process.exitCode = 1; });
