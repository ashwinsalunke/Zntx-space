import { normalizeEvidenceText, safeEvidenceUrl } from "../../../shared/claim-evidence.js";
import { sha256 } from "../jobs.js";
import { SCIENCE_STUDY_DESIGNS as DESIGNS } from "../../../shared/scientific-data.js";

const text = (value, limit) => normalizeEvidenceText(value).slice(0, limit);
const identifier = value => text(value, 240).toLowerCase().replace(/^https?:\/\/(?:dx\.)?doi\.org\//, "");
const doi = value => /^10\.\d{4,9}\/\S+$/.test(identifier(value)) ? identifier(value) : "";
const pmid = value => /^\d{1,12}$/.test(String(value)) ? String(value) : "";
const pmc = value => /^PMC\d{1,12}$/i.test(String(value)) ? String(value).toUpperCase() : "";
const year = value => Number.isInteger(Number(value)) && Number(value) >= 1800 && Number(value) <= 2200 ? Number(value) : null;

const designs = [
  ["systematic-review", /\b(?:systematic (?:literature )?review|meta-analysis)\b/i],
  ["randomized", /\b(?:randomi[sz]ed (?:controlled |clinical |parallel(?:-group)? )?(?:trial|study)|randomly assigned)\b/i],
  ["cohort", /\b(?:prospective cohort|retrospective cohort|cohort study|longitudinal cohort)\b/i],
  ["case-control", /\bcase[- ]control (?:study|design)\b/i],
  ["cross-sectional", /\bcross[- ]sectional (?:study|design|survey)\b/i],
  ["qualitative", /\b(?:qualitative (?:study|research|interviews)|semi[- ]structured interviews)\b/i],
  ["diagnostic-accuracy", /\b(?:diagnostic accuracy (?:study|design)|index test.{0,60}reference standard)\b/i],
  ["case-series", /\b(?:case report|case series)\b/i],
];

export const METHODOLOGY = [
  ["sample", "Sample size", /\b(?:n\s*=\s*\d+|\d[\d,]*\s+(?:participants|patients|subjects|respondents|specimens))\b/i],
  ["allocation", "Assignment", /\b(?:randomly assigned|random allocation|randomi[sz]ed (?:to|assignment|allocation))\b/i],
  ["concealment", "Allocation concealment", /\b(?:allocation concealment|concealed allocation|opaque sealed envelopes)\b/i],
  ["masking", "Masking", /\b(?:(?:single|double|triple)[ -]blind(?:ed)?|unblinded|open[ -]label|mask(?:ed|ing))\b/i],
  ["followup", "Follow-up", /\b(?:follow[- ]?up|followed for|assessed at)\b/i],
  ["confounding", "Confounding", /\b(?:confound(?:er|ers|ing)|propensity scor\w+|adjusted for)\b/i],
  ["endpoint", "Outcome definition", /\b(?:primary outcome|primary endpoint|pre[- ]specified outcome|outcome measure(?:ment)?)\b/i],
];

function study(record, doc = null) {
  const title = text(record.title, 320);
  const source = {
    title, documentId: doc?.id || null,
    doi: doi(record.doi), pmcid: pmc(record.pmcid), pmid: pmid(record.pmid),
    url: safeEvidenceUrl(record.url), pdf: safeEvidenceUrl(record.pdf),
    year: year(record.year), journal: text(record.journal, 180),
    providers: (record.sources || [record.source]).filter(value => typeof value === "string").slice(0, 5),
  };
  const abstract = text(record.abstract, 2600);
  return {
    source, abstract, matchedQueries: record.queries || [], publicText: !doc ? [title, abstract].filter(Boolean).join("\n") : "",
    passages: doc ? doc.result.sections.slice(0, 32)
      .map(section => ({ section: text(section.title, 120), location: section.location, quote: text(section.text, 1800) }))
      .filter(section => section.quote) : [],
    sourceLocation: doc?.result.source || null,
    id: sha256([source.documentId, source.doi, source.pmcid, source.pmid, title, source.url].join("\0")).slice(0, 32),
  };
}

const titleKey = title => title.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();

export function sameStudy(left, right) {
  const a = left.source, b = right.source;
  const keys = ["doi", "pmcid", "pmid"];
  if (keys.some(key => a[key] && b[key] && a[key] !== b[key])) return false;
  if (keys.some(key => a[key] && a[key] === b[key])) return true;
  const title = titleKey(a.title);
  return title.length >= 24 && title.split(" ").length >= 4 && title === titleKey(b.title)
    && (!a.year || !b.year || a.year === b.year);
}

export function collectStudies(documents, returned) {
  const local = documents.map(doc => study(doc.result.source, doc));
  const publicStudies = [];
  const seen = new Set();
  for (const record of returned) {
    if (!record.title || !(record.doi || safeEvidenceUrl(record.url))) continue;
    const candidate = study(record);
    if (seen.has(candidate.id) || !candidate.source.title || !candidate.source.url) continue;
    seen.add(candidate.id);
    const duplicate = [...local, ...publicStudies].find(item => sameStudy(item, candidate));
    if (!duplicate) {
      publicStudies.push(candidate);
      continue;
    }
    duplicate.source.providers = [...new Set([...duplicate.source.providers, ...candidate.source.providers])];
    duplicate.matchedQueries = [...new Set([...duplicate.matchedQueries, ...candidate.matchedQueries])].sort();
    // Abstract provenance is separate from the uploaded file locator.
    if (candidate.abstract.length > duplicate.abstract.length) {
      duplicate.abstract = candidate.abstract;
      duplicate.abstractSource = candidate.source;
      if (!duplicate.source.documentId) duplicate.publicText = candidate.publicText;
    }
  }
  return [...local, ...publicStudies];
}

function evidence(source, quote, field, location = null) {
  return { ...source, documentId: location ? source.documentId : null, quote, field, location };
}

function excerpt(quote, pattern) {
  const match = pattern.exec(quote);
  if (!match) return "";
  // Keep the context for negation and comparing studies cited in an abstract.
  const start = Math.max(0, match.index - 115);
  const end = Math.min(quote.length, match.index + match[0].length + 135);
  return quote.slice(start, end).trim();
}

function passages(study, allowTitle = true) {
  const { source, sourceLocation } = study;
  const method = study.passages.filter(passage => /method|material|design|abstract/i.test(passage.section));
  return [
    ...(allowTitle ? [evidence(source, source.title, "Title", sourceLocation)] : []),
    ...method.map(passage => evidence(source, passage.quote, passage.section, passage.location)),
    ...(study.abstract ? [evidence(study.abstractSource || source, study.abstract, "Abstract")] : []),
  ];
}

function knownDesign(study) {
  if (/\b(?:study protocol|trial protocol|protocol for|design and rationale)\b/i.test(study.source.title))
    return { id: "unclear", label: DESIGNS.unclear, status: "protocol", evidence: evidence(study.source, study.source.title, "Title", study.sourceLocation) };
  for (const passage of passages(study)) {
    const matches = designs.flatMap(([id, pattern]) => {
      const quote = excerpt(passage.quote, pattern);
      return quote ? [{ id, label: DESIGNS[id], evidence: { ...passage, quote } }] : [];
    });
    if (matches.length === 1) return { ...matches[0], status: "candidate" };
    // Reviews often name their included study designs. An explicit synthesis title has precedence.
    if (matches[0]?.id === "systematic-review" && passage.field === "Title")
      return { ...matches[0], status: "candidate" };
    if (matches.length > 1) return { id: "unclear", label: DESIGNS.unclear, status: "conflicting-markers", evidence: matches[0].evidence };
  }
  return { id: "unclear", label: DESIGNS.unclear, status: "not-identified", evidence: null };
}

function assessMethods(study) {
  const material = passages(study, false);
  return METHODOLOGY.map(([id, label, pattern]) => {
    for (const passage of material) {
      const quote = excerpt(passage.quote, pattern);
      if (quote) return { id, label, status: "mention-found", evidence: { ...passage, quote } };
    }
    return { id, label, status: "not-seen", evidence: null };
  });
}

function screen(study, design, criteria) {
  const { source } = study;
  const yearRestricted = criteria.fromYear || criteria.toYear;
  if (source.year && ((criteria.fromYear && source.year < criteria.fromYear) || (criteria.toYear && source.year > criteria.toYear)))
    return { decision: "exclude", reason: "Indexed publication year is outside the selected range.", basis: "Publication metadata" };
  const reasons = [];
  if (yearRestricted && !source.year) reasons.push("Publication year unavailable.");
  if (criteria.designs.length && !criteria.designs.includes(design.id))
    reasons.push(design.id === "unclear" ? "Requested design could not be identified." : "Candidate design is outside the selected designs. Confirm from the paper.");
  const hasAbstract = !!study.abstract || study.passages.some(passage => /abstract/i.test(passage.section));
  if (criteria.requireAbstract && !hasAbstract) reasons.push("Required abstract was unavailable in the retrieved material.");
  if (reasons.length) return { decision: "review", reason: reasons.join(" "), basis: "Screening criteria" };
  return { decision: "include", reason: "Meets the configured metadata criteria. Confirm relevance and eligibility from the paper.", basis: "Provisional screening" };
}

export function assessStudy(study, criteria, ranks) {
  const design = knownDesign(study);
  const methodology = assessMethods(study);
  const found = study.passages.find(passage => /abstract/i.test(passage.section));
  const abstractEvidence = found ? evidence(study.source, found.quote, found.section, found.location)
    : study.abstract ? evidence(study.abstractSource || study.source, study.abstract, "Abstract") : null;
  const coverage = study.passages.length ? "Supplied document excerpts" : study.abstract ? "Indexed abstract" : "Metadata only";
  return {
    id: study.id, source: study.source, matchedQueries: study.matchedQueries, ranks, design,
    methodology, automated: screen(study, design, criteria),
    evidence: evidence(study.source, study.source.title, "Title", study.sourceLocation),
    abstractEvidence, coverage,
    evidenceAssessment: {
      status: coverage === "Metadata only" ? "insufficient-material" : "requires-review",
      markersFound: methodology.filter(item => item.evidence).length,
      markersConsidered: methodology.length,
      missingMarkers: methodology.filter(item => !item.evidence).map(item => item.label),
    },
  };
}

export function studyClaims(studies) {
  return studies.flatMap(study => {
    const excerpts = [study.design.evidence, ...study.methodology.map(item => item.evidence)].filter(Boolean);
    const seen = new Set();
    return excerpts.filter(source => {
      const key = source.field + source.quote;
      return !seen.has(key) && seen.add(key);
    }).slice(0, 4).map(source => ({
      id: sha256(JSON.stringify([study.id, source.field, source.location, source.quote])).slice(0, 32),
      studyId: study.id, statement: source.quote, evidence: source, status: "passage-matched",
    }));
  });
}
