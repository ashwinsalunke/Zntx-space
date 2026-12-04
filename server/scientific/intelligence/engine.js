import { safeEvidenceUrl } from "../../../shared/claim-evidence.js";
import { reportInputs } from "../report.js";
import { scienceFailure } from "../store.js";
import { assessStudy, collectStudies, studyClaims } from "./assessment.js";
import { analyzeMeasurements } from "./measurements.js";
import { hybridRank, scopeOf } from "./vectors.js";

const limit = 32;
const scopeLabel = "Bounded search and document excerpts";

function providerActivity(sources) {
  return (sources || []).slice(0, 4).map(source => ({
    name: source.name, url: safeEvidenceUrl(source.url), status: source.status, returned: source.returned ?? null,
    total: source.total ?? null, code: source.code || null, error: source.error || null, retrieval: source.retrieval ?? null,
    attempts: source.attempts || source.retrieval?.attempts || [],
  }));
}

function withinRun(work, signal) {
  signal.throwIfAborted();
  return new Promise((resolve, reject) => {
    const abort = () => reject(signal.reason);
    signal.addEventListener("abort", abort, { once: true });
    work.then(resolve, reject).finally(() => signal.removeEventListener("abort", abort));
  });
}

async function searchPlan(plan, discover, signal) {
  if (!plan.searchPublic) return { activity: [], records: [], partial: false };
  const start = new Date().toISOString();
  const found = await withinRun(Promise.all(plan.queries.map(async (entry, index) => {
    try {
      const result = await discover(entry.query);
      return {
        ...entry, id: index + 1, status: result.partial ? "partial" : "complete", searchedAt: start,
        retrievedAt: result.retrievedAt, sources: providerActivity(result.sources), coverage: result.coverage,
        records: (result.papers || []).slice(0, limit),
      };
    } catch (failure) {
      return {
        ...entry, id: index + 1, status: "unavailable", searchedAt: start, retrievedAt: null,
        sources: providerActivity(failure?.sources), records: [],
        error: "The public source search did not return usable metadata.",
      };
    }
  })), signal);
  const seen = new Map();
  // Keep the best hits from each expansion represented in the bounded candidate set.
  for (let i = 0; i < limit; i++) {
    for (const result of found) {
      const paper = result.records[i];
      if (!paper) continue;
      const key = String(paper.doi || paper.id || paper.url).toLowerCase();
      if (seen.has(key) || seen.size < limit * 2) {
        const previous = seen.get(key);
        const preferred = !previous || (paper.abstract || "").length > (previous.abstract || "").length ? paper : previous;
        seen.set(key, {
          ...preferred, queries: [...new Set([...(previous?.queries || []), result.id])],
          sources: [...new Set([...(previous?.sources || []), ...(paper.sources || [paper.source])])],
        });
      }
    }
  }
  return {
    activity: found.map(({ records, ...record }) => ({ ...record, candidateRecords: records.length })),
    records: [...seen.values()], partial: found.some(record => record.status !== "complete"),
  };
}

function researchSuggestions(plan, studies) {
  const relevant = studies.filter(study => study.automated.decision !== "exclude" && study.ranks.fused > 0);
  const supports = relevant.slice(0, 3).map(study => study.design.evidence || study.abstractEvidence || study.evidence);
  const missingMethods = relevant.filter(study => study.methodology.some(item => item.id === "endpoint" && !item.evidence));
  const gaps = missingMethods.length ? [{
    title: "Outcome definitions to check in full text",
    description: "The assessed excerpts for these records did not include an explicit outcome-definition marker. The full articles may describe it.",
    uncertainty: "High · bounded excerpts and rule-based screening",
    evidence: missingMethods.slice(0, 3).map(study => study.abstractEvidence || study.evidence),
  }] : [];
  const metadataOnly = relevant.filter(study => study.coverage === "Metadata only");
  if (metadataOnly.length) gaps.push({
    title: "Records needing full-text review",
    description: "These records entered screening from bibliographic metadata. Their methods and findings still need checking.",
    uncertainty: "High · bibliographic metadata only",
    evidence: metadataOnly.slice(0, 3).map(study => study.evidence),
  });
  // These are proposed secondary analyses. They never supply wet-lab or engineering protocols.
  const outcome = plan.outcome || "a prespecified outcome relevant to the question";
  return {
    gaps,
    hypotheses: supports.length ? [{
      status: "proposed",
      test: "For the selected research question, test whether reported estimates for " + outcome
        + " differ between prespecified study-design groups after applying the same population and measurement criteria.",
      nullHypothesis: "Compatible reports do not show a consistent difference between those groups.",
      evaluation: [
        "Record which studies measure the same outcome and give its definition, unit and follow-up.",
        "Compare the direction and reported uncertainty of compatible estimates within study-design groups.",
        "Record sensitivity to exclusions and unverified measurements. Report insufficient evidence if coverage is too limited.",
      ],
      evidence: supports,
    }] : [],
    roadmap: {
      status: "proposed", scope: "Literature review and secondary-data evaluation",
      steps: [
        "Define the population, outcome, comparison and eligibility criteria before screening.",
        "Screen the retrieved reports and document inclusion, exclusion and pending decisions.",
        "Check original outcome definitions, reported uncertainty and study conditions against the source.",
        "Compare compatible reports, record disagreements or missing details, and document the limits of the search.",
      ],
      evidence: supports,
    },
  };
}

export function createIntelligenceEngine({ store, discover, embedder, caches, rank = hybridRank }) {
  return async (job, { signal, progress, recordUsage }) => {
    const { plan, semanticMode, consent, embeddingSignature, revisions } = job.input;
    const external = semanticMode === "public-metadata";
    if (external && (!embedder.configured || embedder.signature !== embeddingSignature || consent?.scope !== semanticMode))
      throw scienceFailure("The external embedding settings changed. Authorize a new research run.", 409);
    const [report] = await reportInputs(store, job.workspace_hash, job.project_id, [job.parent_id], "report");
    const documents = await reportInputs(store, job.workspace_hash, job.project_id, report.result.documentIds, "document");
    if (report.revision !== revisions.report || documents.some((doc, i) => doc.revision !== revisions.documents[i]))
      throw scienceFailure("The selected evidence changed before processing. Start a fresh research run.", 409);
    await progress(20, plan.searchPublic ? "Searching public literature metadata" : "Reading report evidence");
    const search = await searchPlan(plan, discover, signal);
    const candidates = collectStudies(documents, search.records).slice(0, limit);
    await progress(47, "Ranking studies by relevance");
    const { rankMap, usage } = await rank(plan.queries[0].query, candidates, {
      caches, embedder, external, scope: scopeOf(job), signal, recordUsage,
    });
    await progress(70, "Screening studies and checking measurements");
    const studies = candidates.map(candidate => assessStudy(candidate, plan.criteria, rankMap.get(candidate.id)))
      .sort((a, b) => b.ranks.fused - a.ranks.fused || a.id.localeCompare(b.id));
    const claims = studyClaims(studies);
    const readings = analyzeMeasurements(documents, report, studies);
    const suggestions = researchSuggestions(plan, studies);
    const limitations = [
      "This run assesses bounded search results and supplied excerpts. Relevance ranks and reporting markers are separate from evidence quality.",
      "Study designs and methodology mentions are candidates for human verification. Missing markers can reflect limited source coverage.",
      "Numerical comparisons require explicit matching conditions and comparable reported confidence intervals. No statistical pooling is performed.",
    ];
    if (search.partial) limitations.push("At least one public search was unavailable or partial. See search activity for affected sources.");
    if (!plan.searchPublic) limitations.push("The search was limited to supplied report evidence.");
    if (readings.total > readings.observations.length) limitations.push("The analysis shows a bounded subset of the report's extracted measurements.");
    await progress(92, "Saving verification and research proposals");
    return {
      title: job.title, reportId: job.parent_id, plan, scope: scopeLabel, documentIds: report.result.documentIds,
      search: { activity: search.activity, partial: search.partial, candidateLimit: limit, considered: candidates.length },
      studies, claims, measurements: readings.observations, contradictions: readings.contradictions, comparability: readings.comparability,
      screeningHistory: [], limitations, retrieval: usage, ...suggestions,
    };
  };
}
