import { FIGURE_CLASSES, FIGURE_LAYOUT_SCHEMA, digitizeFigure } from "../../shared/scientific-vision.js";
import { normalizeEvidenceText, safeEvidenceUrl } from "../../shared/claim-evidence.js";
import { decodeScientificBytes, validateRaster } from "./files.js";
import { sha256 } from "./jobs.js";
import { scienceFailure } from "./store.js";

const MAX_PREVIEW = 975 * 1024;
const FIGURE_IMAGE = "vision-original";
const digestPattern = /^[a-f0-9]{64}$/;
const keyPattern = /^[A-Z]{14}-[A-Z]{10}-[A-Z]$/;
const supported = new Set(["chemical-structure", "multi-compound"]);
const unsupported = /\b(?:markush|polymers?|repeat(?:ing)? units?|variable substituents?|r[- ]groups?|ball[- ]and[- ]stick|3d models?)\b/i;
const clean = (value, max) => normalizeEvidenceText(value).slice(0, max);

export const ORIGINAL_FIGURE_ASSET = FIGURE_IMAGE;

export function figureRect(value) {
  if (!Array.isArray(value) || value.length !== 4
      || value.some(point => !Number.isFinite(point) || point < 0 || point > 1)
      || value[2] - value[0] < 0.01 || value[3] - value[1] < 0.01)
    throw scienceFailure("Pick two corners of a visible region within the page.");
  return value.map(point => Math.round(point * 1e6) / 1e6);
}

export function figureSelection(doc, body, preview = false) {
  const selected = doc.result.figures?.find(item => item.id === body.figureId);
  if (body.figureId && !selected) throw scienceFailure("This figure is unavailable in the source.", 404);
  if (!preview && body.region === undefined && selected?.fileId)
    return { figureId: selected.id, crop: null };
  const { page, fileId } = body;
  if (!Number.isInteger(page) || page < 1 || page > 60 || !doc.input.files.some(file => file.id === fileId && file.mediaType === "application/pdf"))
    throw scienceFailure("Choose an attached PDF and a page from 1 to 60.");
  if (selected?.location.page && selected.location.fileId !== fileId)
    throw scienceFailure("Select the original PDF for this figure caption.");
  if (selected?.location.page && selected.location.page !== page)
    throw scienceFailure("Select the same page as the figure caption.");
  return { figureId: selected?.id || "", crop: { fileId, page, region: preview ? [0, 0, 1, 1] : figureRect(body.region) } };
}

export function figureOptions(body) {
  const mode = body.mode ?? "prepare";
  const classification = body.classification || null;
  if (!["prepare", "recognize", "interpret"].includes(mode)
      || (classification !== null && !Object.hasOwn(FIGURE_CLASSES, classification)))
    throw scienceFailure("Choose a supported figure type and action.");
  const segmentation = mode === "recognize" ? body.segmentation || "single" : "single";
  if (!["single", "panels", "manual"].includes(segmentation))
    throw scienceFailure("Choose single, panel or manual segmentation.");
  const regions = segmentation === "manual" ? body.regions : [];
  if (!Array.isArray(regions) || regions.length > 6 || (segmentation === "manual" && regions.length < 1))
    throw scienceFailure("Choose up to six compound regions.");
  return { mode, classification, segmentation, regions: regions.map(figureRect) };
}

function assetDetails(asset) {
  if (asset?.mediaType !== "image/png") throw scienceFailure("This figure has no eligible raster preview.", 422);
  const bytes = decodeScientificBytes(asset.data, MAX_PREVIEW);
  const dimensions = validateRaster(bytes, asset.mediaType, 2_100_000);
  const digest = sha256(bytes);
  if (asset.sha256 && asset.sha256 !== digest) throw scienceFailure("The figure image digest does not match.", 502);
  return { bytes, dimensions, digest };
}

export async function acquireFigure(doc, selection, processor, files, signal) {
  const selected = doc.result.figures?.find(item => item.id === selection.figureId);
  if (!selection.crop) {
    const asset = doc.result.assets?.[selected?.fileId];
    const details = assetDetails(asset);
    const location = selected.location;
    return { selected, asset, details, location, method: "extracted-figure" };
  }
  const { fileId, page, region } = selection.crop;
  const original = (await files.load(doc)).find(file => file.id === fileId);
  if (!original) throw scienceFailure("This PDF is unavailable in the source bundle.", 404);
  const rendered = await processor.renderFigure(original, page, region, signal);
  const info = doc.input.files.find(file => file.id === original.id);
  if (rendered.location?.fileId !== info.id || rendered.location.sha256 !== info.sha256 || rendered.location.fileName !== info.name
      || rendered.location.page !== page || JSON.stringify(rendered.region) !== JSON.stringify(region)
      || !Array.isArray(rendered.location.bbox) || rendered.location.bbox.length !== 4
      || rendered.location.bbox.some(value => !Number.isFinite(value)))
    throw scienceFailure("The rendered region could not be linked to the original PDF.", 502);
  return {
    selected, asset: rendered.asset, details: assetDetails(rendered.asset), location: rendered.location,
    pageCount: rendered.pageCount, method: "pdf-page-region",
  };
}

function interpretationContext(doc, source, selected, asset) {
  const indexed = new Map();
  const add = (label, text, location) => {
    const excerpt = clean(text, 1200);
    if (!excerpt) return;
    const sourceKey = "T" + (indexed.size + 1);
    indexed.set(sourceKey, { sourceKey, heading: label, text: excerpt, location });
  };
  add("Figure caption", source.caption, source.captionLocation || source.location);
  if (/^\d{1,5}[a-z]?$/i.test(selected?.number || "")) {
    const marker = new RegExp("\\b(?:fig\\.?|figure)\\s*" + selected.number + "\\b", "i");
    for (const section of doc.result.sections || []) {
      if (indexed.size >= 5) break;
      if (marker.test(section.text)) {
        const offset = section.text.search(marker);
        add(section.title, section.text.slice(Math.max(0, offset - 200), offset + 900), section.location);
      }
    }
  }
  return {
    indexed,
    request: {
      passages: [...indexed.values()].map(({ location: _loc, ...passage }) => passage),
      images: [{ sourceKey: "F1", label: source.label, caption: source.caption, mediaType: asset.mediaType, data: asset.data }],
      figureLayout: true,
    },
  };
}

export function validateInterpretation(data, indexed, evidence) {
  const possible = FIGURE_LAYOUT_SCHEMA.properties.limitations.items.enum;
  if (typeof data?.layout !== "string" || !Object.hasOwn(FIGURE_CLASSES, data.layout)
      || !Array.isArray(data.excerpts) || data.excerpts.length > 6 || !Array.isArray(data.limitations)
      || data.limitations.length > 5 || data.limitations.some(limit => !possible.includes(limit)))
    throw scienceFailure("ScrapeTx AI returned an invalid figure interpretation.", 502);
  const passages = [];
  for (const item of data.excerpts) {
    const original = indexed.get(item?.sourceKey);
    const quote = typeof item?.quote === "string" ? clean(item.quote, 600) : "";
    if (original && quote.length >= 8 && original.text.includes(quote) && !passages.some(passage => passage.quote === quote))
      passages.push({ quote, heading: original.heading, evidence: { ...evidence, location: original.location } });
  }
  const limitations = [...new Set([...data.limitations, ...(!evidence.caption ? ["caption-missing"] : [])])];
  return {
    layout: data.layout, method: "ScrapeTx AI layout suggestion",
    verification: "needs-review", passages, limitations, omittedExcerpts: data.excerpts.length - passages.length, evidence,
  };
}

export async function inspectStructure(processor, smiles, signal) {
  if (typeof smiles !== "string" || !/^[!-~]{1,1200}$/.test(smiles) || /[*>~]/.test(smiles))
    throw scienceFailure("Supply one supported small-molecule SMILES. Generic atoms, repeats and reaction notation require source review.", 422);
  const shape = await processor.molecule(smiles, signal, true);
  if (typeof shape.isomericSmiles !== "string" || typeof shape.connectivitySmiles !== "string"
      || (shape.inchiKey !== null && !keyPattern.test(shape.inchiKey)) || !Array.isArray(shape.properties)
      || shape.properties.some(property => !Number.isFinite(property.value))
      || typeof shape.svg !== "string" || !shape.svg.includes("<svg") || Buffer.byteLength(shape.svg) > 110_000
      || typeof shape.molfile !== "string" || !/M  END[\r\n]/.test(shape.molfile) || Buffer.byteLength(shape.molfile) > 24_000)
    throw scienceFailure("The molecular validation result was incomplete.", 502);
  return shape;
}

function validateRecognition(result, evidence) {
  if (result?.imageDigest !== evidence.imageDigest || !Array.isArray(result.candidates) || result.candidates.length > 6
      || typeof result.engine !== "string" || result.engine.length > 80)
    throw scienceFailure("The recognition result does not match the selected source image.", 502);
  return result.candidates.map((candidate, index) => {
    const { bounds, meanTokenConfidence, smiles } = candidate;
    const inputBounds = candidate.inputBounds ?? bounds;
    const { width, height } = evidence.dimensions;
    if (!Array.isArray(bounds) || bounds.length !== 4 || bounds.some(n => !Number.isInteger(n))
        || bounds[0] < 0 || bounds[1] < 0 || bounds[2] > width || bounds[3] > height
        || bounds[2] <= bounds[0] || bounds[3] <= bounds[1] || typeof smiles !== "string" || smiles.length > 1200
        || !Array.isArray(inputBounds) || inputBounds.length !== 4 || inputBounds.some(n => !Number.isInteger(n))
        || inputBounds[0] < bounds[0] || inputBounds[1] < bounds[1] || inputBounds[2] > bounds[2] || inputBounds[3] > bounds[3]
        || inputBounds[2] <= inputBounds[0] || inputBounds[3] <= inputBounds[1]
        || (meanTokenConfidence !== null && (!Number.isFinite(meanTokenConfidence) || meanTokenConfidence < 0 || meanTokenConfidence > 1)))
      throw scienceFailure("A recognized structure region was outside the validated source image.", 502);
    return { id: "region-" + (index + 1), label: "Region " + (index + 1), bounds, inputBounds, smiles, meanTokenConfidence };
  });
}

export async function processFigure({ job, doc, processor, files, ai, context }) {
  const { selection, options, consent } = job.input;
  const { progress, signal, recordUsage } = context;
  await progress(23, "Loading the selected figure");
  const { asset, details, selected, location, method } = await acquireFigure(doc, selection, processor, files, signal);
  const label = selected?.label || "PDF region on page " + location.page;
  const classification = options.classification
    ? { kind: options.classification, method: "user-selected", reviewRequired: true }
    : selected?.classification && Object.hasOwn(FIGURE_CLASSES, selected.classification.kind) ? selected.classification
      : { kind: "other", method: "unclassified", reviewRequired: true };
  const source = {
    documentId: doc.id, url: safeEvidenceUrl(doc.result.source.url), title: doc.result.source.title,
    label, number: selected?.number || null, caption: selected?.caption || "",
    captionLocation: selected?.location || null, location, imageDigest: details.digest, dimensions: details.dimensions, method,
  };
  const restrictions = unsupported.test(source.caption) || classification.kind === "reaction-diagram"
    ? "This source indicates a reaction scheme, generic group, polymer or 3D depiction. Select an individual supported 2D structure."
    : "";
  const output = {
    title: label, source, classification, restrictions, warnings: [],
    supplements: (doc.result.tables || []).filter(item => item.method === "supplement-dataset")
      .map(item => ({ label: item.label, location: item.location })),
    candidates: [], structures: [], digitizations: [],
    assets: { [FIGURE_IMAGE]: { mediaType: asset.mediaType, data: asset.data, sha256: details.digest } },
  };
  if (options.mode === "recognize") {
    if (restrictions || !supported.has(classification.kind))
      throw scienceFailure(restrictions || "Choose the chemical structure or compound panel class before recognition.", 422);
    await progress(45, "Recognizing candidate molecular diagrams");
    const result = await processor.recognizeFigure(asset, options.segmentation, options.regions, signal);
    output.recognition = { engine: result.engine, segmentation: options.segmentation };
    output.warnings = Array.isArray(result?.warnings) ? result.warnings.filter(item => typeof item === "string").slice(0, 8).map(item => clean(item, 220)) : [];
    for (const candidate of validateRecognition(result, source)) {
      let molecule = null;
      let note = "No supported structure could be resolved.";
      if (candidate.smiles) {
        try {
          molecule = await inspectStructure(processor, candidate.smiles, signal);
          note = molecule.stereochemistry?.unassigned ? "One or more stereo assignments are unresolved. Compare to the original."
            : molecule.fragments > 1 ? "Multiple disconnected fragments require review."
              : "RDKit parsed this candidate. Compare it to its source image.";
        } catch (error) {
          if (error.status !== 422) throw error;
          note = error.message;
        }
      }
      const { svg: _svg, molfile: _mol, ...summary } = molecule || {};
      output.candidates.push({ ...candidate, molecule: molecule ? summary : null, verification: "needs-review", note });
      if (molecule) {
        output.assets["structure-" + candidate.id] = { svg: molecule.svg, molfile: molecule.molfile };
        output.structures.push({
          id: candidate.id, label: candidate.label, bounds: candidate.bounds, inputSmiles: candidate.smiles,
          molecule: summary, verification: "needs-review", reviews: [], registry: null,
        });
      }
    }
  }
  if (options.mode === "interpret") {
    if (consent?.provider !== "google" || consent.signature !== ai.signature || !ai.configured)
      throw scienceFailure("The interpretation needs a configured provider and current image-sharing permission.", 403);
    if (details.bytes.length > 450 * 1024)
      throw scienceFailure("Select a smaller figure region for interpretation.", 413);
    await progress(55, "Checking layout and source excerpts with ScrapeTx AI");
    const prompt = interpretationContext(doc, source, selected, asset);
    output.interpretation = validateInterpretation(await ai.generate(prompt.request, signal, recordUsage), prompt.indexed, source);
  }
  await progress(92, "Saving the figure and its source locations");
  return output;
}

export async function identifyStructure(lookup, molecule) {
  if (!keyPattern.test(molecule.inchiKey || "")) return { status: "unavailable", records: [] };
  try {
    const found = await lookup(molecule.inchiKey);
    const records = found.results.filter(match => match.inchiKey === molecule.inchiKey && /^\d{1,12}$/.test(match.cid))
      .slice(0, 5).map(match => ({
        cid: String(match.cid), chemblId: /^CHEMBL\d+$/.test(match.chemblId || "") ? match.chemblId : null,
        title: clean(match.name, 220),
      }));
    return { status: records.length ? "matched" : "no-exact-match", records, retrievedAt: found.retrievedAt || null };
  } catch {
    return { status: "unavailable", records: [] };
  }
}

export function structureSdf(molfile, source, structure) {
  const fields = {
    SCRAPETX_DOCUMENT_ID: source.documentId,
    SCRAPETX_SOURCE_URL: source.url,
    SCRAPETX_SOURCE_SHA256: source.location?.sha256,
    SCRAPETX_FIGURE_NUMBER: source.number,
    SCRAPETX_FIGURE_SHA256: source.imageDigest,
    SCRAPETX_PDF_PAGE: source.location?.page,
    SCRAPETX_PDF_BBOX: source.location?.bbox?.join(", "),
    SCRAPETX_IMAGE_REGION: structure.bounds?.join(", "),
    SCRAPETX_VERIFICATION: structure.verification,
  };
  const properties = Object.entries(fields).filter(([, value]) => value).map(([name, value]) =>
    ">  <" + name + ">\n" + clean(value, 1200) + "\n\n");
  return molfile.trimEnd() + "\n" + properties.join("") + "$$$$\n";
}

export function saveDigitization(input, source) {
  if (!digestPattern.test(source.imageDigest)) throw scienceFailure("This figure has no validated image digest.", 422);
  try { return digitizeFigure(input, source); }
  catch (error) { throw scienceFailure(error.message, 422); }
}
