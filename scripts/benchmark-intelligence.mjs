import assert from "node:assert/strict";
import { mkdtemp, readFile, rm } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { assessStudy, collectStudies, studyClaims } from "../server/scientific/intelligence/assessment.js";
import { buildIntelligencePlan } from "../server/scientific/intelligence/plan.js";
import { createIntelligenceVectors, hybridRank } from "../server/scientific/intelligence/vectors.js";

const fixture = JSON.parse(await readFile(new URL("../fixtures/scientific/intelligence-corpus.json", import.meta.url)));
const candidates = collectStudies([], fixture.records.map(row => ({ ...row, url: "https://doi.org/" + row.doi, source: "Synthetic fixture" })));
const expected = new Map(fixture.records.map(record => [record.doi, record]));
const directory = await mkdtemp(join(tmpdir(), "scrapetx-rank-benchmark-"));
const caches = createIntelligenceVectors({ directory, env: {} });
const options = { caches, scope: { workspace: "fixture", project: "fixture" }, signal: AbortSignal.timeout(5000) };

try {
  const plan = buildIntelligencePlan({ question: fixture.question, criteria: { requireAbstract: true } });
  const start = performance.now();
  const first = await hybridRank(plan.queries[0].query, candidates, options);
  const coldMs = performance.now() - start;
  const warmStart = performance.now();
  const second = await hybridRank(plan.queries[0].query, candidates, options);
  const warmMs = performance.now() - warmStart;
  assert.deepEqual(first.rankMap, second.rankMap);
  const studies = candidates.map(study => assessStudy(study, plan.criteria, first.rankMap.get(study.id)))
    .sort((a, b) => b.ranks.fused - a.ranks.fused);
  const claims = studyClaims(studies);
  const relevantFound = studies.slice(0, 3).filter(study => fixture.relevant.includes(study.source.doi)).length;
  const classified = studies.filter(study => study.design.id === expected.get(study.source.doi).design).length;
  const anchored = claims.filter(claim => {
    const record = expected.get(claim.evidence.doi);
    return (claim.evidence.field === "Title" ? record.title : record.abstract).includes(claim.statement);
  }).length;
  const missingHandled = studies.filter(study => study.automated.decision === "review" && study.coverage === "Metadata only").length;
  console.log(JSON.stringify({
    documents: studies.length, relevantFoundAt3: relevantFound, precisionAt3: relevantFound / 3, studyDesignMatches: classified,
    claimPassagesMatched: anchored, claimPassagesTested: claims.length, missingAbstractRoutedToReview: missingHandled,
    coldMs: Number(coldMs.toFixed(2)), warmMs: Number(warmMs.toFixed(2)), warmCacheHits: second.usage.conceptCacheHits,
    externalProviderCalls: 0, externalProviderCostUSD: 0, scope: "Hand-labeled synthetic titles and abstracts.",
  }, null, 2));
  assert.equal(relevantFound, 3);
  assert.equal(classified, studies.length);
  assert.ok(claims.length > 0);
  assert.equal(anchored, claims.length);
  assert.equal(missingHandled, 1);
  assert.equal(second.usage.conceptCacheHits, candidates.length + 1);
} finally {
  caches.close();
  await rm(directory, { recursive: true, force: true });
}
