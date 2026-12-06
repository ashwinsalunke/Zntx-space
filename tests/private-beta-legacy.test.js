import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import test from "node:test";
import { betaOwnerScope, enableBetaEgress } from "../server/beta-egress.js";
import { createCloudStorage } from "../server/cloud-storage.js";

const workspace = "a".repeat(64);
const owner = createHash("sha256").update(workspace).digest("hex");

test("private compatibility operations meter external requests before sending them", async () => {
  const before = globalThis.fetch;
  const seen = [];
  let allowance = false;
  try {
    globalThis.fetch = async (url, options) => {
      seen.push([String(url), options]);
      return new Response(JSON.stringify({ ok: true }), { status: String(url).includes("/internal/") && !allowance ? 429 : 200 });
    };
    enableBetaEgress({
      SCRAPETX_BETA_ENABLED: "1", SCRAPETX_LEGACY_PRIVATE: "1", SCRAPETX_PYTHON_URL: "http://backend:5180",
      SCRAPETX_INTERNAL_TOKEN: "private-fixture-token", SUPABASE_URL: "https://db.example.test", SCIENTIFIC_SERVICE_URL: "http://scientific-service:8787",
    });
    const endpoint = "https://api.crossref.org/works";
    const withOwner = operation => betaOwnerScope({ get: key => key === "X-Workspace-Token" ? workspace : undefined }, null, operation);
    await assert.rejects(fetch(endpoint), { status: 403 });
    await assert.rejects(withOwner(() => fetch(endpoint)), { status: 429 });
    assert.deepEqual(seen.map(([url]) => url), ["http://backend:5180/internal/v1/beta/external"]);
    assert.equal(seen[0][1].headers["X-Scrapetx-Workspace-Hash"], owner);
    assert.equal(Object.hasOwn(seen[0][1].headers, "X-Workspace-Token"), false);
    allowance = true;
    assert.ok((await withOwner(() => fetch(endpoint))).ok);
    assert.equal(seen[2][1].redirect, "error");
    await assert.rejects(withOwner(() => fetch("https://generativelanguage.googleapis.com/v1beta/models/example:generateContent")), { status: 403 });
  } finally {
    globalThis.fetch = before;
  }
});

test("server-only compatibility storage adds its selected scope to reads, writes and deletes", async () => {
  const calls = [];
  const storage = createCloudStorage({ url: "https://db.example.test", key: "sb_secret_fixture", serverOnly: true,
    fetchImpl: async (url, options) => {
      calls.push({ url: new URL(url), ...options });
      return new Response("[]", { status: 200 });
    },
  });
  await storage(workspace, "GET", "collection=eq.notes");
  await storage(workspace, "POST", "on_conflict=workspace_hash,collection,id", { id: "note", collection: "notes", workspace_hash: "bad" });
  await storage(workspace, "DELETE", "collection=eq.notes&id=eq.note");
  for (const index of [0, 2]) assert.equal(calls[index].url.searchParams.get("workspace_hash"), "eq." + owner);
  assert.equal(JSON.parse(calls[1].body).workspace_hash, owner);
  assert.ok(calls.every(entry => !entry.headers["X-Workspace-Token"]));
});
