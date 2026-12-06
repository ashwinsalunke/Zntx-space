import assert from "node:assert/strict";
import { test } from "node:test";
import { csvCell } from "../shared/csv.js";
import { csv } from "../src/lib.js";

test("CSV keeps imported text inert and preserves plain signed measurements", () => {
  for (const value of [" =value", "\uFEFF＠value", "\nNotes", "\tNotes", " -value"]) {
    assert.equal(csvCell(value), `"'${value}"`);
  }
  assert.equal(csvCell('Signal, "counts"'), '"Signal, ""counts"""');
  assert.equal(csvCell("-1.25e-3"), '"-1.25e-3"');
  assert.equal(csvCell(-1.25), '"-1.25"');
  assert.equal(csvCell(null), '""');
});

test("paper exports keep an untrusted title in one text cell and retain source links", () => {
  const paper = { title: ' ＝Reference, "draft"', doi: "10.1000/example" };
  assert.match(csv([paper]), /"' ＝Reference, ""draft"""/);
  assert.match(csv([paper]), /"https:\/\/doi\.org\/10\.1000\/example"/);
});
