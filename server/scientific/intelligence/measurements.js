import { scientificLocation } from "../../../shared/scientific-data.js";
import { sha256 } from "../jobs.js";
import { sameStudy } from "./assessment.js";

const units = new Map([
  ["g", ["mass", "mg", 1000]], ["mg", ["mass", "mg", 1]], ["µg", ["mass", "mg", 0.001]], ["ng", ["mass", "mg", 0.000001]],
  ["L", ["volume", "mL", 1000]], ["mL", ["volume", "mL", 1]], ["µL", ["volume", "mL", 0.001]],
  ["g/L", ["mass concentration", "mg/L", 1000]], ["mg/L", ["mass concentration", "mg/L", 1]],
  ["µg/mL", ["mass concentration", "mg/L", 1]], ["ng/mL", ["mass concentration", "mg/L", 0.001]],
  ["mg/mL", ["mass concentration", "mg/L", 1000]], ["µg/L", ["mass concentration", "mg/L", 0.001]],
  ["mol/L", ["amount concentration", "mmol/L", 1000]], ["mmol/L", ["amount concentration", "mmol/L", 1]],
  ["µmol/L", ["amount concentration", "mmol/L", 0.001]], ["mM", ["amount concentration", "mmol/L", 1]],
  ["µM", ["amount concentration", "mmol/L", 0.001]], ["M", ["amount concentration", "mmol/L", 1000]],
  ["s", ["time", "s", 1]], ["min", ["time", "s", 60]], ["h", ["time", "s", 3600]],
  ["d", ["time", "s", 86400]], ["day", ["time", "s", 86400]], ["days", ["time", "s", 86400]],
  ["mmHg", ["pressure", "mmHg", 1]], ["%", ["percentage", "%", 1]], ["pH", ["pH", "pH", 1]],
]);

export function normalizeMeasurement(row) {
  const key = row.unit?.replace(/[μu](?=[gLlmM])/g, "µ").replaceAll(" ", "")
    .replace(/(^|\/)([mµ]?)l(?=\/|$)/g, "$1$2L");
  const conversion = units.get(key);
  if (!conversion || !Number.isFinite(row.value)) return null;
  const [dimension, unit, factor] = conversion;
  const convert = value => Number.isFinite(value) && Number.isFinite(value * factor)
    && (value === 0 || value * factor !== 0) ? Number((value * factor).toPrecision(15)) : null;
  const value = convert(row.value);
  if (value === null) return null;
  const uncertainty = row.uncertainty && {
    kind: row.uncertainty.kind,
    confidenceLevel: row.uncertainty.confidenceLevel || null,
    value: convert(row.uncertainty.value),
    lower: convert(row.uncertainty.lower),
    upper: convert(row.uncertainty.upper),
  };
  return { value, unit, factor, dimension, comparator: row.comparator, uncertainty };
}

const keyOf = value => String(value ?? "").normalize("NFKC").toLowerCase().replace(/[\s_-]+/g, " ").trim();
const conditionValue = value => String(value ?? "").normalize("NFC").replace(/\s+/g, " ").trim();
const separated = (upper, lower) => lower - upper > Number.EPSILON * 8 * Math.max(Math.abs(upper), Math.abs(lower));
const conditionKeys = {
  population: "population", specimen: "population", "sample type": "population",
  method: "method", assay: "method", instrument: "method",
  "time point": "time", timepoint: "time", "follow up": "time", time: "time",
  intervention: "intervention", exposure: "intervention", comparator: "comparator", control: "comparator",
};
function conditionSignature(conditions, comparative) {
  const entries = new Map();
  for (const item of conditions) {
    const name = keyOf(item.name);
    const key = Object.hasOwn(conditionKeys, name) ? conditionKeys[name] : name;
    const value = conditionValue(item.value);
    if (!key || !value || /^(?:n\/a|n\.a\.|none|unknown|not (?:reported|specified|available)|-)$/i.test(value)
        || (entries.has(key) && entries.get(key) !== value)) return null;
    entries.set(key, value);
  }
  const required = comparative ? ["population", "method", "time", "intervention", "comparator"] : ["population", "method", "time"];
  if (!required.every(key => entries.has(key))) return null;
  return JSON.stringify([...entries].sort(([a], [b]) => a.localeCompare(b)));
}

export function analyzeMeasurements(documents, report, studies) {
  const limit = 180;
  const byteLimit = 1_800_000;
  const observations = [];
  let bytes = 0;
  const methods = new Map(studies.filter(study => study.source.documentId).map(study => [study.source.documentId, study]));
  const sources = [...documents, report];
  const total = sources.reduce((sum, source) => sum + source.result.measurements.length, 0);
  // Interleave inputs, so a large supplement cannot consume the entire analysis budget.
  for (let i = 0; observations.length < limit && sources.some(source => i < source.result.measurements.length); i++) {
    for (const source of sources) {
      const row = source.result.measurements[i];
      if (!row || observations.length >= limit) continue;
      const observation = {
        ...row, id: sha256(source.id + "\0" + row.id).slice(0, 32), readingId: row.id, reviewJobId: source.id,
        normalized: normalizeMeasurement(row), locator: scientificLocation(row.evidence.location),
      };
      const size = Buffer.byteLength(JSON.stringify(observation));
      if (size + bytes > byteLimit) continue;
      bytes += size;
      observations.push(observation);
    }
  }
  const groups = new Map();
  const coverage = { eligible: 0, reviewOrIncomplete: 0, noDesign: 0, missingConditions: 0, comparablePairs: 0 };
  for (const row of observations) {
    const study = methods.get(row.evidence.documentId);
    const design = study?.design.id;
    const reported = row.normalized?.uncertainty;
    const confidence = /^(?:[1-9]\d)(?:\.\d+)?%$/.test(reported?.confidenceLevel || "") ? reported.confidenceLevel : "";
    if (!["source-matched", "human-verified"].includes(row.verificationStatus) || row.comparator !== "=" || row.dataKind !== "measured"
        || reported?.kind !== "ci" || !confidence || !Number.isFinite(reported.lower) || !Number.isFinite(reported.upper)
        || reported.lower > row.normalized.value || reported.upper < row.normalized.value) {
      coverage.reviewOrIncomplete++;
      continue;
    }
    if (!design || design === "unclear" || study.automated.decision !== "include") {
      coverage.noDesign++;
      continue;
    }
    const condition = conditionSignature(row.conditions, ["randomized", "cohort", "case-control"].includes(design));
    if (!condition) { coverage.missingConditions++; continue; }
    coverage.eligible++;
    const group = JSON.stringify([keyOf(row.metric), row.normalized.dimension, design, condition, confidence]);
    if (!groups.has(group)) groups.set(group, []);
    groups.get(group).push(row);
  }
  const flags = [];
  for (const group of groups.values()) {
    for (let i = 0; i < group.length; i++) {
      for (const second of group.slice(i + 1)) {
        const first = group[i];
        if (first.evidence.documentId === second.evidence.documentId || first.evidence.location.sha256 === second.evidence.location.sha256
            || sameStudy(methods.get(first.evidence.documentId), methods.get(second.evidence.documentId))) continue;
        coverage.comparablePairs++;
        const a = first.normalized.uncertainty, b = second.normalized.uncertainty;
        if (flags.length < 16 && (separated(a.upper, b.lower) || separated(b.upper, a.lower))) flags.push({
          metric: first.metric, readingIds: [first.id, second.id], unit: first.normalized.unit,
          confidenceLevel: a.confidenceLevel, status: "review", condition: first.conditions,
          intervals: [[a.lower, a.upper], [b.lower, b.upper]], evidence: [first.evidence, second.evidence],
        });
      }
    }
  }
  return { observations, contradictions: flags, comparability: coverage, total };
}
