import test from "node:test";
import assert from "node:assert/strict";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { mkdtemp, rm } from "node:fs/promises";
import { buildIntelligencePlan } from "../server/scientific/intelligence/plan.js";
import { collectStudies, assessStudy } from "../server/scientific/intelligence/assessment.js";
import { analyzeMeasurements, normalizeMeasurement } from "../server/scientific/intelligence/measurements.js";
import { createIntelligenceVectors, hybridRank } from "../server/scientific/intelligence/vectors.js";
import { providerUsage } from "../server/scientific/usage.js";

const criteria = buildIntelligencePlan({ question: "Chromatography measurements" }).criteria;

test("planner only creates bounded, inspectable queries and validates screening inputs", () => {
  const plan = buildIntelligencePlan({ question: "What are RCTs on high blood pressure?", population: "Older adults", outcome: "Stroke", criteria: { designs: ["randomized", "randomized"] } });
  assert.equal(plan.queries.length, 2);
  assert.match(plan.queries[1].query, /randomized controlled trial.*hypertension.*cerebrovascular accident/i);
  assert.deepEqual(plan.criteria.designs, ["randomized"]);
  assert.throws(() => buildIntelligencePlan({ question: "Study", criteria: { fromYear: 2024, toYear: 2000 } }), /starting year/);
  assert.throws(() => buildIntelligencePlan({ question: "Outcomes", criteria: { designs: [["cohort"]] } }), /supported/);
});

function makeStudy(id, value, unit, lower, upper, time = "2 h", phase = "M") {
  const title = "Material concentration in a cross-sectional study, site " + id;
  const location = { fileId: "file", fileName: id + ".xml", sha256: id, row: 2, column: 2 };
  const doi = "10.0000/intelligence." + id;
  const reading = {
    id: "r1", metric: "Reported concentration", value, unit, originalValue: String(value),
    comparator: "=", uncertainty: { kind: "ci", lower, upper, confidenceLevel: "95%" },
    conditions: [{ name: "Population", value: "Synthetic specimens" }, { name: "Assay", value: phase }, { name: "Time point", value: time }],
    dataKind: "measured", method: "jats-table", verificationStatus: "source-matched",
    evidence: { documentId: id, title, url: "https://doi.org/" + doi, location, quote: [value, unit, lower, upper, "95%"].join(" | ") },
  };
  return { id, result: { source: { title, url: reading.evidence.url, doi, location }, sections: [], measurements: [reading] } };
}

test("measurement comparisons preserve unit, reject missing comparisons and link explicitly matched intervals", () => {
  const documents = [
    makeStudy("a", 1.5, "µg/mL", 1, 2),
    makeStudy("b", 0.004, "g/L", 0.003, 0.005),
    makeStudy("c", 6, "mg/L", 5, 7, "-2 h"),
    makeStudy("d", 8, "mg/L", 7, 9, "2 h", "m"),
    makeStudy("e", 12, "µmol/L", 9, 13),
    makeStudy("f", 5, "mg/L", 4, 6),
  ];
  documents[5].result.measurements[0].conditions = [];
  const studies = collectStudies(documents, []).map(item => assessStudy(item, criteria, {}));
  const data = analyzeMeasurements(documents, { id: "r", result: { measurements: [] } }, studies);
  assert.equal(data.comparability.comparablePairs, 1);
  assert.equal(data.comparability.missingConditions, 1);
  assert.deepEqual(data.contradictions[0].intervals, [[1, 2], [3, 5]]);
  assert.deepEqual(data.contradictions[0].evidence.map(evidence => evidence.documentId), ["a", "b"]);
  assert.equal(data.observations[1].unit, "g/L");
  assert.equal(data.observations[1].value, 0.004);
  assert.equal(data.observations[1].normalized.value, 4);
  assert.equal(data.observations[4].normalized.unit, "mmol/L");
  assert.equal(normalizeMeasurement({ unit: "ug/ml", value: 8, comparator: "<" }).comparator, "<");
  assert.equal(normalizeMeasurement({ unit: "mg/L", value: null }), null);
  assert.equal(normalizeMeasurement({ unit: "IU", value: 7 }), null);
  documents[1].result.measurements[0].verificationStatus = "rejected";
  assert.deepEqual(analyzeMeasurements(documents, { id: "r", result: { measurements: [] } }, studies).contradictions, []);
});

test("unavailable external semantics falls back locally with workspace-scoped cache and no fabricated usage", async () => {
  const directory = await mkdtemp(join(tmpdir(), "intel-cache-test-"));
  const caches = createIntelligenceVectors({ directory, env: {} });
  const item = { title: "Stroke risk and hypertension in a cohort of older adults", source: "Synthetic", url: "https://example.com/test" };
  const studies = collectStudies([], [item]);
  const config = { caches, embedder: { signature: "fixture", embed: async () => { throw Object.assign(new Error(), { code: "EMBEDDINGS_UNAVAILABLE" }); } },
    external: true, signal: new AbortController().signal, scope: { workspace: "owner-a", project: "project-a" } };
  try {
    const result = await hybridRank("high blood pressure and stroke", studies, config);
    assert.equal(result.usage.external, "fallback");
    assert.equal(result.rankMap.get(studies[0].id).conceptRank, 1);
    const warm = await hybridRank("high blood pressure and stroke", studies, config);
    const other = await hybridRank("high blood pressure and stroke", studies, { ...config, scope: { workspace: "owner-b", project: "project-a" } });
    assert.equal(warm.usage.conceptCacheHits, 2);
    assert.equal(other.usage.conceptCacheHits, 0);
    const estimate = providerUsage("embedding", {}, { inputTextBytes: 160 });
    assert.equal(estimate.inputTokens, null);
    assert.equal(estimate.inputTokenEstimate, 40);
    assert.equal(estimate.estimatedUsd, null);
    assert.equal(providerUsage("embedding", { SCIENTIFIC_EMBEDDING_USD_PER_MTOK: "5" }, { inputTextBytes: 160, outcome: "unavailable" }).estimatedUsd, null);
  } finally {
    caches.close();
    await rm(directory, { recursive: true, force: true });
  }
});
