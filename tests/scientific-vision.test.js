import test from "node:test";
import assert from "node:assert/strict";
import { digitizeFigure, digitizationCsv, FIGURE_CLASSES } from "../shared/scientific-vision.js";
import { figureSelection, validateInterpretation } from "../server/scientific/vision.js";

const source = { documentId: "figure-document", url: "https://example.org/source", dimensions: { width: 1000, height: 800 },
  imageDigest: "1".repeat(64), location: { page: 2, bbox: [25, 30, 225, 130], sha256: "2".repeat(64) }, caption: "Figure 1. Calibrated plot." };
const x = { unit: "s", scale: "linear", anchors: [{ x: .15, y: .8, value: 10 }, { x: .85, y: .8, value: 80 }] };
const y = { unit: "AU", scale: "log", anchors: [{ x: .15, y: .8, value: 1 }, { x: .15, y: .2, value: 100 }] };

test("graph estimates retain original units and image and PDF coordinates, with exact calibrated values", () => {
  const output = digitizeFigure({ axes: { x, y }, series: [
    { name: "Control", points: [{ x: .15, y: .8 }, { x: .5, y: .5 }, { x: .85, y: .2 }] },
    { name: "=Other", points: [{ x: .92, y: .5 }] },
  ] }, source);
  const control = output.series[0].points;
  assert.deepEqual(control.map(point => [point.x, point.y]), [[10, 1], [45, 10], [80, 100]]);
  assert.deepEqual(control[1].source, { x: .5, y: .5, pixelX: 500, pixelY: 400, pdf: { page: 2, x: 125, y: 80 } });
  assert.equal(output.series[1].points[0].outsideCalibration, true);
  assert.equal(output.kind, "digitized-estimate");
  assert.equal(output.verification, "estimated");
  const csv = digitizationCsv(output);
  assert.match(csv, /"X estimate","X unit","Y estimate","Y unit"/);
  assert.match(csv, /"'=Other"/);
  assert.match(csv, /"45","s","10","AU","digitized-estimate","false","500","400","2","125","80"/);
});

test("missing tick values, parallel axes and malformed record values fail explicitly", () => {
  const series = [{ name: "A", points: [{ x: .5, y: .5 }] }];
  assert.throws(() => digitizeFigure({ axes: { x, y: x }, series }, source), /close to parallel/);
  assert.throws(() => digitizeFigure({ axes: { x, y: { ...y, anchors: [{ ...y.anchors[0], value: 0 }, y.anchors[1]] } }, series }, source), /positive/);
  assert.throws(() => digitizeFigure({ axes: { x: { ...x, anchors: [null, x.anchors[1]] }, y }, series }, source), /two labeled/);
  assert.throws(() => digitizeFigure({ axes: { x, y }, series: [{ name: "A", points: [{ x: 2, y: 0 }] }] }, source), /within/);
});

test("a captioned PDF figure can only be cropped from its own original page", () => {
  const doc = {
    input: { files: ["source", "supplement"].map(id => ({ id, mediaType: "application/pdf" })) },
    result: { figures: [{ id: "figure-1", location: { fileId: "source", page: 2 } }] },
  };
  const selection = { figureId: "figure-1", page: 2, region: [.1, .1, .72, .73] };
  assert.throws(() => figureSelection(doc, { ...selection, fileId: "supplement" }), /original PDF/);
  assert.throws(() => figureSelection(doc, { ...selection, fileId: "source", page: 3 }), /same page/);
  assert.deepEqual(figureSelection(doc, { ...selection, fileId: "source" }).crop.region, selection.region);
});

test("figure layout suggestions keep literal evidence and reject unsupplied or invented excerpts", () => {
  const input = new Map([["T1", { text: source.caption, heading: "Figure caption", location: source.location }]]);
  const result = validateInterpretation({
    layout: "line-graph", limitations: ["layout-uncertain"],
    excerpts: [{ sourceKey: "T1", quote: "Calibrated plot." }, { sourceKey: "T1", quote: "Part A had 96 peaks." }, { sourceKey: "T2", quote: "Calibrated plot." }],
  }, input, source);
  assert.equal(result.verification, "needs-review");
  assert.equal(result.omittedExcerpts, 2);
  assert.equal(result.passages[0].evidence.imageDigest, source.imageDigest);
  assert.ok(Object.hasOwn(FIGURE_CLASSES, result.layout));
  assert.throws(() => validateInterpretation({ layout: "no schema", limitations: [], excerpts: [] }, input, source), /invalid figure/);
});
