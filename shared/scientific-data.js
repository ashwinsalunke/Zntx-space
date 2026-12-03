export const SCIENCE_UPLOAD_TYPE = "application/vnd.scrapetx.scientific+json";
export const SCIENCE_FILE_BYTES = 8 * 1024 * 1024;
export const SCIENCE_MAX_FILES = 8;
export const SCIENCE_FILE_TYPES = {
  ".xml": "application/xml", ".jats": "application/xml",
  ".pdf": "application/pdf", ".csv": "text/csv", ".tsv": "text/tab-separated-values",
  ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
};
export const SCIENCE_DATA_LABELS = {
  measured: "Measured", calculated: "Calculated", predicted: "Predicted",
  digitized: "Digitized by source", unspecified: "Unspecified by source",
};
export const SCIENCE_METHOD_LABELS = {
  "jats-table": "JATS table", "pdf-table": "PDF table",
  "supplement-dataset": "Supplied dataset", "ai-text": "AI-proposed text extraction",
};
export const SCIENCE_CHECK_LABELS = {
  "source-matched": "Source matched", "needs-review": "Needs review",
  "human-verified": "Manually checked", rejected: "Rejected",
};
export const SCIENCE_STUDY_DESIGNS = Object.freeze({
  randomized: "Randomized trial", cohort: "Cohort study", "case-control": "Case-control study",
  "cross-sectional": "Cross-sectional study", qualitative: "Qualitative study", "systematic-review": "Systematic review",
  "diagnostic-accuracy": "Diagnostic accuracy study", "case-series": "Case report or series", unclear: "Design unclear",
});

export function scientificLocation(loc = {}) {
  return [
    loc.fileName,
    loc.page && "page " + loc.page,
    loc.section,
    loc.anchor && "anchor " + loc.anchor,
    loc.line && "line " + loc.line,
    loc.row && "row " + loc.row,
    loc.column && "column " + loc.column,
  ].filter(Boolean).join(" · ");
}

export function measurementGroups(rows) {
  const groups = new Map();
  for (const row of rows) {
    if (!["source-matched", "human-verified"].includes(row.verificationStatus)
        || row.comparator !== "=" || !Number.isFinite(row.value) || !row.unit
        || !row.evidence?.quote || !row.evidence?.documentId) continue;
    const conditions = [...row.conditions].sort((a, b) => a.name.localeCompare(b.name) || a.value.localeCompare(b.value));
    const key = JSON.stringify([row.metric, row.unit, row.dataKind, conditions]);
    if (!groups.has(key)) groups.set(key, { key, metric: row.metric, unit: row.unit, dataKind: row.dataKind, conditions, rows: [] });
    groups.get(key).rows.push(row);
  }
  return [...groups.values()];
}

function csvCell(value) {
  const raw = String(value ?? "");
  // Preserve signed plain numbers and neutralise workbook formula syntax.
  const safe = /^[\s\uFEFF]*[=+\-@\t\r\n]/.test(raw) && !/^[+-]\d+(?:\.\d+)?(?:e[+-]?\d+)?$/i.test(raw) ? "'" + raw : raw;
  return '"' + safe.replaceAll('"', '""') + '"';
}

export function scientificMeasurementCsv(rows, { normalized = false } = {}) {
  const fields = [
    ["Metric", row => row.metric],
    ["Label", row => row.label],
    ["Original value", row => row.originalValue],
    ["Numeric value", row => row.value],
    ["Comparator", row => row.comparator],
    ["Original unit", row => row.unit],
    ...(normalized ? [
      ["Normalized value", row => row.normalized?.value],
      ["Normalized unit", row => row.normalized?.unit],
      ["Normalized uncertainty", row => row.normalized?.uncertainty ? JSON.stringify(row.normalized.uncertainty) : ""],
    ] : []),
    ["Uncertainty", row => row.uncertainty ? JSON.stringify(row.uncertainty) : ""],
    ["Study conditions", row => row.conditions.map(item => item.name + ": " + item.value).join(" | ")],
    ["Data kind", row => row.dataKind],
    ["Extraction method", row => row.method],
    ["Verification", row => row.verificationStatus],
    ["Reviewed at", row => row.review?.at],
    ["Source title", row => row.evidence.title],
    ["Source URL", row => row.evidence.url],
    ["Document ID", row => row.evidence.documentId],
    ["Source SHA-256", row => row.evidence.location.sha256],
    ["Location", row => scientificLocation(row.evidence.location)],
    ["Bounding box", row => row.evidence.location.bbox?.join(", ")],
    ["Evidence", row => row.evidence.quote],
  ];
  return [fields.map(([name]) => csvCell(name)).join(","), ...rows.map(row => fields.map(([, read]) => csvCell(read(row))).join(","))].join("\r\n") + "\r\n";
}
