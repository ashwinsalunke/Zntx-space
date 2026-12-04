export const FIGURE_CLASSES = Object.freeze({
  "chemical-structure": "Chemical structure",
  "multi-compound": "Compound panel",
  "reaction-diagram": "Reaction diagram",
  "line-graph": "Line graph",
  "bar-chart": "Bar chart",
  "scatter-plot": "Scatter plot",
  spectrum: "Scientific spectrum",
  chromatogram: "Chromatogram",
  microscopy: "Microscopy",
  "biological-pathway": "Biological pathway diagram",
  other: "Other illustration",
});

export const FIGURE_LAYOUT_SCHEMA = {
  type: "object",
  properties: {
    layout: { type: "string", enum: Object.keys(FIGURE_CLASSES) },
    excerpts: {
      type: "array", maxItems: 6, items: {
        type: "object", properties: { sourceKey: { type: "string" }, quote: { type: "string" } },
        required: ["sourceKey", "quote"],
      },
    },
    limitations: {
      type: "array", maxItems: 5,
      items: { type: "string", enum: ["unclear-legend", "limited-resolution", "multiple-panels", "caption-missing", "layout-uncertain"] },
    },
  },
  required: ["layout", "excerpts", "limitations"],
};

const cleanLabel = (value, max, fallback = "") => {
  if (value === undefined && fallback !== "") return fallback;
  if (typeof value !== "string" || value.length > max || /[\u0000-\u001f\u007f]/.test(value))
    throw Error("Enter a valid label or original axis unit.");
  return value.trim();
};
const coordinate = value => typeof value === "number" && Number.isFinite(value) && value >= 0 && value <= 1;
const cross = (a, b) => a.x * b.y - a.y * b.x;
const subtract = (a, b) => ({ x: a.x - b.x, y: a.y - b.y });
const round = value => Number(value.toPrecision(12));

function axis(input) {
  const { anchors, scale } = input ?? {};
  if (!["linear", "log"].includes(scale) || !Array.isArray(anchors) || anchors.length !== 2
      || [...anchors].some(point => !point || !coordinate(point.x) || !coordinate(point.y) || !Number.isFinite(point.value)))
    throw Error("Supply two labeled calibration points per axis.");
  const [first, second] = anchors.map(point => ({ x: point.x, y: point.y, value: point.value }));
  const direction = subtract(second, first);
  if (first.value === second.value || Math.hypot(direction.x, direction.y) < 0.01
      || (scale === "log" && (first.value <= 0 || second.value <= 0)))
    throw Error("Use distinct calibration ticks and positive values on logarithmic axes.");
  return { scale, unit: cleanLabel(input.unit ?? "", 48), anchors: [first, second], direction };
}

function interpolate(calibration, t) {
  const [first, second] = calibration.anchors;
  const value = calibration.scale === "linear"
    ? first.value + t * (second.value - first.value)
    : Math.exp(Math.log(first.value) + t * (Math.log(second.value) - Math.log(first.value)));
  if (!Number.isFinite(value) || (value <= 0 && calibration.scale === "log")) throw Error("A point is outside the supported numerical range.");
  return round(value);
}

export function digitizeFigure(input, evidence) {
  const x = axis(input?.axes?.x);
  const y = axis(input?.axes?.y);
  const determinant = cross(x.direction, y.direction);
  if (Math.abs(determinant) < 0.16 * Math.hypot(x.direction.x, x.direction.y) * Math.hypot(y.direction.x, y.direction.y))
    throw Error("The two calibrated axes are too close to parallel.");
  const { dimensions, location } = evidence;
  if (!Array.isArray(input.series) || !input.series.length || input.series.length > 6
      || input.series.some(series => !Array.isArray(series?.points) || !series.points.length)
      || input.series.reduce((sum, series) => sum + series.points.length, 0) > 600)
    throw Error("Use one to six series and up to 600 estimated points.");
  const { direction: _dx, ...xAxis } = x;
  const { direction: _dy, ...yAxis } = y;
  return {
    kind: "digitized-estimate", method: "User-assisted axis calibration", verification: "estimated",
    axes: { x: xAxis, y: yAxis }, evidence,
    series: input.series.map((series, index) => ({
      name: cleanLabel(series.name, 100, "Series " + (index + 1)) || "Series " + (index + 1),
      points: series.points.map(point => {
        if (!point || !coordinate(point.x) || !coordinate(point.y)) throw Error("Every point must lie within the rendered source image.");
        const tx = cross(subtract(point, x.anchors[0]), y.direction) / determinant;
        const ty = cross(x.direction, subtract(point, y.anchors[0])) / determinant;
        const pdf = location?.page && location.bbox?.length === 4 ? {
          page: location.page, x: round(location.bbox[0] + point.x * (location.bbox[2] - location.bbox[0])),
          y: round(location.bbox[1] + point.y * (location.bbox[3] - location.bbox[1])),
        } : null;
        return {
          x: interpolate(x, tx), y: interpolate(y, ty), source: {
            x: point.x, y: point.y, pixelX: round(point.x * dimensions.width), pixelY: round(point.y * dimensions.height), pdf,
          },
          outsideCalibration: tx < -1e-9 || tx > 1 + 1e-9 || ty < -1e-9 || ty > 1 + 1e-9,
        };
      }),
    })),
  };
}

export function digitizationCsv(output) {
  const encode = value => {
    const text = String(value ?? "");
    const safe = typeof value !== "number" && /^[\s\uFEFF]*[=+\-@\t\r\n]/.test(text) ? "'" + text : text;
    return '"' + safe.replaceAll('"', '""') + '"';
  };
  const header = ["Series", "X estimate", "X unit", "Y estimate", "Y unit", "Data kind",
    "Extrapolated", "Source X pixel", "Source Y pixel", "PDF page", "PDF X", "PDF Y",
    "Document ID", "Original source", "Source file SHA-256", "Figure SHA-256"];
  const rows = output.series.flatMap(series => series.points.map(point => [
    series.name, point.x, output.axes.x.unit, point.y, output.axes.y.unit, output.kind, point.outsideCalibration,
    point.source.pixelX, point.source.pixelY, point.source.pdf?.page, point.source.pdf?.x, point.source.pdf?.y,
    output.evidence.documentId, output.evidence.url, output.evidence.location?.sha256, output.evidence.imageDigest,
  ]));
  return [header, ...rows].map(row => row.map(encode).join(",")).join("\r\n") + "\r\n";
}
