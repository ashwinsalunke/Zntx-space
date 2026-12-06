import { normalizeEvidenceText, safeEvidenceUrl } from "../../shared/claim-evidence.js";
import { SCIENCE_DATA_LABELS } from "../../shared/scientific-data.js";
import { SCIENCE_PARSER_VERSION } from "./client.js";
import { decodeScientificBytes, validateRaster } from "./files.js";
import { sha256 } from "./jobs.js";
import { scienceFailure } from "./store.js";

export const SCIENTIFIC_AI_SCHEMA = {
  type: "object", properties: {
    measurements: { type: "array", maxItems: 20, items: {
      type: "object", properties: {
        sourceKey: { type: "string" }, metric: { type: "string" },
        originalValueAndUnit: { type: "string" }, quote: { type: "string" },
      }, required: ["sourceKey", "metric", "originalValueAndUnit", "quote"],
    } },
    figureLabels: { type: "array", maxItems: 12, items: {
      type: "object", properties: { sourceKey: { type: "string" }, label: { type: "string" } },
      required: ["sourceKey", "label"],
    } },
  }, required: ["measurements", "figureLabels"],
};

const resultError = () => scienceFailure("The scientific result could not be linked to its original source.", 502);
const identifier = /^10\.\d{4,9}\/\S{1,230}$/i;
const doiUrl = doi => identifier.test(doi) ? "https://doi.org/" + doi.split("/").map(encodeURIComponent).join("/") : "";
const rawScalar = /^(<=|>=|[<>≤≥≈~=])?\s*([+−-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+−-]?\d+)?)(?:\s*(?:±|\+\/-)\s*[+−-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+−-]?\d+)?)?$/;

function checkTableReading(item, table) {
  const evidence = item.evidence;
  const { row, column, fileId } = evidence.location;
  const cells = Number.isInteger(row) && row > 1 && table?.rows[row - 1];
  const original = cells && Number.isInteger(column) && column > 0 && cells[column - 1];
  if (!original || original !== item.originalValue || fileId !== table.location.fileId
      || table.method !== item.method || !Object.hasOwn(SCIENCE_DATA_LABELS, item.dataKind)
      || !["source-matched", "needs-review"].includes(item.verificationStatus)
      || evidence.quote !== [table.rows[0].join(" | "), cells.join(" | ")].join("\n")
      || (item.unit && !evidence.quote.includes(item.unit))) throw resultError();
  if (item.value !== null) {
    const match = original.match(rawScalar);
    if (!match || !Number.isFinite(item.value) || Number(match[2].replaceAll("−", "-")) !== item.value
        || (match[1] || "=") !== item.comparator) throw resultError();
  }
  if (item.verificationStatus === "source-matched" && (item.value === null || typeof item.unit !== "string" || !item.unit))
    throw resultError();
}

export function documentResult(row, output) {
  if (output.version !== SCIENCE_PARSER_VERSION || !["jats", "pdf", "csv", "image"].includes(output.format) || !output.source
      || !["sections", "tables", "figures", "measurements", "warnings"].every(key => Array.isArray(output[key])))
    throw resultError();
  const { files, pmcid, provider } = row.input;
  const validLocation = location => location && files.some(file =>
    file.id === location.fileId && file.sha256 === location.sha256 && file.name === location.fileName);
  if (!validLocation(output.source) || (pmcid && pmcid !== output.source.pmcid)
      || ![...output.sections, ...output.tables, ...output.figures, ...(output.references || [])].every(entry => validLocation(entry.location)))
    throw resultError();
  const url = pmcid ? (provider === "pmc-oai" ? "https://pmc.ncbi.nlm.nih.gov/articles/" : "https://europepmc.org/articles/") + pmcid : doiUrl(output.source.doi);
  const source = {
    ...output.source, url, title: String(output.source.title || row.title).slice(0, 320),
    licenseUrl: safeEvidenceUrl(output.source.licenseUrl),
    acquisition: pmcid ? (provider === "pmc-oai" ? "PubMed Central OAI-PMH" : "Europe PMC open-access XML") : "Supplied file",
    retrievedAt: row.created_at,
  };
  const tables = new Map(output.tables.map(table => [table.id, table]));
  const measurements = output.measurements.map(item => {
    if (!validLocation(item.evidence?.location) || !item.evidence.quote || !Array.isArray(item.conditions))
      throw resultError();
    checkTableReading(item, tables.get(item.evidence.location.table));
    return { ...item, evidence: { ...item.evidence, documentId: row.id, title: source.title, url } };
  });
  const figures = output.figures.map(figure => {
    if (figure.location.graphicSource && !validLocation(figure.location.graphicSource)) throw resultError();
    if (figure.fileId) {
      const asset = output.assets?.[figure.fileId];
      if (!asset || asset.mediaType !== "image/png") throw resultError();
      const image = decodeScientificBytes(asset.data, 1024 * 1024);
      const dimensions = validateRaster(image, asset.mediaType);
      const digest = sha256(image);
      if ((figure.imageDigest && figure.imageDigest !== digest) || (asset.sha256 && asset.sha256 !== digest)) throw resultError();
      return { ...figure, imageDigest: digest, dimensions };
    }
    return figure;
  });
  const references = (output.references || []).map(reference => ({ ...reference, url: doiUrl(reference.doi) }));
  return { ...output, title: source.title, source, measurements, figures, references };
}

function sourceEvidence(doc, loc, quote) {
  return { documentId: doc.id, title: doc.result.source.title, url: doc.result.source.url, location: loc, quote };
}

export function prepareScientificAi(documents, attachImages) {
  const passages = [];
  const images = [];
  const textSources = new Map();
  const visualSources = new Map();
  let usedImageBytes = 0;
  const sections = documents.flatMap(doc => doc.result.sections.map(section => ({ doc, section })));
  sections.sort((a, b) => Number(/result|finding/i.test(b.section.title)) - Number(/result|finding/i.test(a.section.title)));
  for (const { doc, section } of sections) {
    if (passages.length >= 12) break;
    if (!/\d/.test(section.text)) continue;
    const sourceKey = "T" + (passages.length + 1);
    const text = section.text.slice(0, 1900);
    passages.push({ sourceKey, heading: section.title, text });
    textSources.set(sourceKey, sourceEvidence(doc, section.location, text));
  }
  if (attachImages) {
    for (const doc of documents) {
      for (const figure of doc.result.figures) {
        if (images.length >= 2) break;
        const asset = doc.result.assets?.[figure.fileId];
        if (!asset || asset.data.length > 614_400 || usedImageBytes + asset.data.length > 900_000) continue;
        const sourceKey = "F" + (images.length + 1);
        usedImageBytes += asset.data.length;
        images.push({ sourceKey, label: figure.label, caption: figure.caption, ...asset });
        visualSources.set(sourceKey, {
          ...sourceEvidence(doc, figure.location, figure.caption), fileId: figure.fileId, label: figure.label,
        });
      }
    }
  }
  return { passages, images, textSources, visualSources };
}

const scalar = /^(<=|>=|[<>≤≥≈~=])?\s*([+−-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+−-]?\d+)?)\s+([\p{L}µμ°%][\p{L}\p{N}µμ°%/·^²³+−-]{0,27})$/u;
const escapeRegex = text => text.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
const hasLiteral = (quote, token) => new RegExp("(?<![\\p{L}\\p{N}.,+−<>-])" + escapeRegex(token) + "(?![\\p{L}\\p{N}])", "u").test(quote);

export function validateScientificAi(output, context) {
  if (!Array.isArray(output?.measurements) || output.measurements.length > 20
      || !Array.isArray(output.figureLabels) || output.figureLabels.length > 12)
    throw scienceFailure("ScrapeTx AI returned an invalid scientific extraction structure.", 502);
  const seen = new Set();
  const measurements = [];
  const figureLabels = [];
  let omitted = 0;
  for (const item of output.measurements) {
    const source = context.textSources.get(item?.sourceKey);
    const quote = typeof item?.quote === "string" ? normalizeEvidenceText(item.quote) : "";
    const metric = typeof item?.metric === "string" ? normalizeEvidenceText(item.metric) : "";
    const original = typeof item?.originalValueAndUnit === "string" ? normalizeEvidenceText(item.originalValueAndUnit) : "";
    const parsed = original.length <= 70 ? original.match(scalar) : null;
    const value = parsed ? Number(parsed[2].replaceAll("−", "-")) : null;
    const key = [item?.sourceKey, metric, original].join("|");
    if (!source || quote.length < 20 || quote.length > 800 || !metric || metric.length > 100 || !parsed || !Number.isFinite(value)
        || (value === 0 && /[1-9]/.test(parsed[2].split(/[eE]/, 1)[0]))
        || !normalizeEvidenceText(source.quote).includes(quote) || !quote.includes(metric) || !hasLiteral(quote, original) || seen.has(key)) {
      omitted++;
      continue;
    }
    seen.add(key);
    measurements.push({
      id: "ai-" + sha256(key).slice(0, 32), metric, label: item.sourceKey,
      originalValue: (parsed[1] || "") + parsed[2], originalValueAndUnit: original,
      value, comparator: parsed[1] || "=", unit: parsed[3], conditions: [], uncertainty: null,
      dataKind: "unspecified", method: "ai-text", verificationStatus: "needs-review",
      reviewReasons: ["Confirm the value, original unit and scientific context in the full source."],
      evidence: { ...source, quote },
    });
  }
  for (const item of output.figureLabels) {
    const source = context.visualSources.get(item?.sourceKey);
    const label = typeof item?.label === "string" ? normalizeEvidenceText(item.label) : "";
    const key = item?.sourceKey + "|" + label;
    if (!source || !label || label.length > 120 || /[\u0000-\u001f\u007f]/.test(label) || seen.has(key)) {
      omitted++;
      continue;
    }
    seen.add(key);
    figureLabels.push({ id: "label-" + sha256(key).slice(0, 24), label, verificationStatus: "needs-review", evidence: source });
  }
  return { measurements, figureLabels, omitted };
}

export async function reportInputs(store, workspace, project, ids, kind) {
  const rows = await Promise.all(ids.map(id => store.get(workspace, id)));
  if (rows.some(row => !row || row.project_id !== project || row.kind !== kind || row.status !== "completed"))
    throw scienceFailure("Choose completed sources from the same project.", 400);
  return rows;
}
