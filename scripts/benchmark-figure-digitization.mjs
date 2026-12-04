import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { performance } from "node:perf_hooks";
import { digitizeFigure } from "../shared/scientific-vision.js";

const files = new URL("../fixtures/scientific/vision/", import.meta.url);
const digest = bytes => createHash("sha256").update(bytes).digest("hex");

function benchmark(name, axes, positions, reference, width, height, identity) {
  const normalized = ([x, y]) => ({ x: x / width, y: y / height });
  const calibrated = Object.fromEntries(Object.entries(axes).map(([axis, value]) => [axis, {
    ...value, anchors: value.anchors.map(([x, y, reading]) => ({ ...normalized([x, y]), value: reading })),
  }]));
  const evidence = { dimensions: { width, height }, ...identity };
  const started = performance.now();
  const result = digitizeFigure({ axes: calibrated, series: [{ name, points: positions.map(normalized) }] }, evidence);
  const processingMs = performance.now() - started;
  const stats = {};
  for (const [i, axis] of ["x", "y"].entries()) {
    const errors = result.series[0].points.map((point, sample) => Math.abs(point[axis] - reference[sample][i]));
    stats[axis] = { unit: axes[axis].unit, meanAbsoluteError: errors.reduce((sum, error) => sum + error, 0) / errors.length,
      maxAbsoluteError: Math.max(...errors) };
  }
  return { dataset: name, points: positions.length, statistics: stats, processingMs: Number(processingMs.toFixed(3)) };
}

const pdf = await readFile(new URL("synthetic-calibration.pdf", files));
// Positions in the vector fixture use the top-left page origin.
const synthetic = benchmark("Synthetic vector PDF", {
  x: { unit: "s", scale: "linear", anchors: [[60, 235, 0], [340, 235, 10]] },
  y: { unit: "AU", scale: "log", anchors: [[60, 235, 1], [60, 55, 100]] },
}, [[60, 235], [120, 192], [200, 145], [340, 55]], [[0, 1], [15 / 7, 10 ** (43 / 90)], [5, 10], [10, 100]], 400, 300,
{ location: { page: 1, bbox: [0, 0, 400, 300], sha256: digest(pdf) } });
assert.ok(synthetic.statistics.x.maxAbsoluteError < 1e-9 && synthetic.statistics.y.maxAbsoluteError < 1e-9);

const [chart, raw] = await Promise.all([
  readFile(new URL("gistemp-annual-mean.png", files)), readFile(new URL("gistemp-annual-mean.csv", files), "utf8"),
]);
const annualMeans = new Map(raw.split(/\r?\n/).filter(line => /^\d{4},/.test(line)).map(line => {
  const [year, value] = line.split(",");
  return [Number(year), Number(value)];
}));
// Hand-located centers of plotted annual-mean square markers, in image pixels.
const annotated = [
  [1880, 176, 429], [1893, 258, 460], [1904, 326, 498], [1926, 464, 412], [1944, 577, 338], [1964, 702, 433],
  [1981, 808, 311], [1998, 915, 241], [2016, 1027, 145], [2024, 1077, 81], [2025, 1084, 103],
];
const real = benchmark("Published NASA GISTEMP annual means", {
  x: { unit: "year", scale: "linear", anchors: [[176, 552, 1880], [1052, 552, 2020]] },
  y: { unit: "°C", scale: "linear", anchors: [[131, 505, -.5], [131, 88, 1.25]] },
}, annotated.map(([, x, y]) => [x, y]), annotated.map(([year]) => [year, annualMeans.get(year)]), 1130, 600,
{ imageDigest: digest(chart) });
assert.ok(real.statistics.x.maxAbsoluteError < .15 && real.statistics.y.maxAbsoluteError < .007);
console.log(JSON.stringify([synthetic, real], null, 2));
