import test from "node:test";
import assert from "node:assert/strict";
import { exportBetaFeedback, readBetaFeedback, removeBetaFeedback, saveBetaFeedback } from "../src/beta-feedback.js";

function memoryStorage() {
  const store = new Map();
  return { getItem: key => store.get(key) ?? null, setItem: (key, value) => store.set(key, value) };
}

test("practice copies use independent credentials without changing the main workspace or its pending requests", async () => {
  const originalLocal = Object.getOwnPropertyDescriptor(globalThis, "localStorage");
  const originalSession = Object.getOwnPropertyDescriptor(globalThis, "sessionStorage");
  const local = memoryStorage(), session = memoryStorage();
  const module = version => import("../src/workspace-scope.js?" + version);
  Object.defineProperty(globalThis, "localStorage", { value: local, configurable: true });
  Object.defineProperty(globalThis, "sessionStorage", { value: session, configurable: true });
  try {
    const main = await module("main");
    const original = main.requireWorkspaceToken();
    assert.equal(main.workspaceStorage(), local);
    local.setItem("scrapetx-project:" + original, "existing-project");
    const first = main.startPractice("literature");
    assert.equal(main.requireWorkspaceToken(), original);
    const opened = await module("first");
    assert.equal(opened.requireWorkspaceToken(), first.workspace);
    assert.equal(opened.workspaceStorage(), session);
    const fresh = opened.startPractice("literature");
    assert.notEqual(first.project, fresh.project);
    assert.notEqual(first.workspace, fresh.workspace);
    assert.equal(opened.requireWorkspaceToken(), first.workspace);
    assert.equal(main.workspaceStorage(), local);
    const second = await module("second");
    assert.equal(second.requireWorkspaceToken(), fresh.workspace);
    assert.ok(second.practiceCopies().every(copy => !Object.hasOwn(copy, "workspace")));
    second.openPractice(first.project);
    assert.equal((await module("reopened")).requireWorkspaceToken(), first.workspace);
    second.exitPractice();
    assert.equal((await module("returned")).requireWorkspaceToken(), original);
    assert.equal(local.getItem("scrapetx-project:" + original), "existing-project");
  } finally {
    if (originalLocal) Object.defineProperty(globalThis, "localStorage", originalLocal);
    else delete globalThis.localStorage;
    if (originalSession) Object.defineProperty(globalThis, "sessionStorage", originalSession);
    else delete globalThis.sessionStorage;
  }
});

test("beta feedback exports only submitted fields and removes no workspace data", () => {
  const local = memoryStorage();
  local.setItem("saved-research", "sentinel");
  const saved = saveBetaFeedback(local, { category: "citation", message: "  Inspect the cited passage.  ",
    rating: 3, confidentialWorkspace: "Never include this", screenshot: "Never include this" });
  const [entry] = saved;
  assert.deepEqual(readBetaFeedback(local), saved);
  assert.deepEqual(JSON.parse(exportBetaFeedback(saved)), { feedback: [{
    category: "citation", message: "Inspect the cited passage.", rating: 3, createdAt: entry.createdAt,
  }] });
  assert.throws(() => saveBetaFeedback(local, { category: "not-a-category", message: "Invalid" }));
  assert.throws(() => saveBetaFeedback(local, { category: "bug", message: " " }));
  assert.throws(() => saveBetaFeedback(local, { category: "satisfaction", rating: 6 }));
  assert.throws(() => saveBetaFeedback(local, { category: "bug", message: "x".repeat(1501) }));
  assert.equal(saveBetaFeedback(local, { category: "satisfaction", rating: 5 })[0].rating, 5);
  assert.equal(removeBetaFeedback(local, entry.id).length, 1);
  assert.equal(local.getItem("saved-research"), "sentinel");
});
