export const entityTypes = {
  drug: "Drug", compound: "Compound", disease: "Disease", phenotype: "Phenotype", gene: "Gene", protein: "Protein",
  target: "Biological target", excipient: "Excipient", formulation: "Formulation", paper: "Paper", trial: "Clinical trial",
  method: "Method", measurement: "Measurement", statistic: "Statistic", study: "Study", outcome: "Outcome",
  class: "Chemical class", claim: "Claim", dataset: "Dataset", document: "Source document",
};

export const relations = {
  targets: "Reported target", "reported-indication": "Reported indication", "chemical-class": "Chemical class",
  "contains-excipient": "Contains excipient", "reports-measurement": "Reports measurement", investigates: "Investigates intervention",
  "evaluates-outcome": "Evaluates outcome", "uses-dataset": "Uses dataset", "reported-activity": "Reported activity",
  "claim-evidence": "Claim evidence", "reports-method": "Reports method", cites: "Cites", "encoded-protein": "Encoded protein",
};

export const reviewStates = {
  "needs-review": "Needs review", "source-matched": "Source matched", verified: "Reviewed", rejected: "Rejected",
};

export const graphFilters = { q: "", kind: "", predicate: "", review: "", root: "", depth: 1, page: 0 };

export function previewDate(value) {
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(new Date(value));
}
