const value = ["y", "Value column", ["value", "measurement", "response"]];
const predictor = ["x", "Predictor column", ["x", "time", "concentration"]];
const group = ["group", "Group column", ["group", "arm", "category"]];
const time = ["x", "Time column", ["time", "hour", "day"]];
const paired = [
  ["x", "First measurement column", ["before", "baseline", "first"]],
  ["y", "Second measurement column", ["after", "follow_up", "second"]],
];
const reviewFields = [
  ["study", "Study identifier"], ["cohort", "Independent cohort"], ["outcome", "Outcome"],
  ["context", "Comparison and follow-up"], ["measure", "Effect measure"], ["effect", "Effect estimate"],
  ["se", "Standard error"], ["source", "Source link"], ["decision", "Screening decision"],
  ["reason", "Decision reason"], ["risk", "Risk-of-bias judgment"],
].map(([key, label]) => [key, label, [key]]);

export const methods = {
  descriptive: { label: "Descriptive statistics", fields: [value], optional: group },
  welch: { label: "Welch two-sample t-test", fields: [value, group] },
  "paired-t": { label: "Paired t-test", fields: paired },
  "one-sample-t": { label: "One-sample t-test", fields: [value], options: [["reference", "Reference mean", true]] },
  anova: { label: "One-way ANOVA", fields: [value, group] },
  ols: { label: "Linear regression", fields: [predictor, value], xunit: "Predictor unit" },
  dissolution: { label: "Dissolution and release kinetics", fields: [time, ["y", "Cumulative release column", ["release", "release_percent", "value"]]], time: true },
  calibration: { label: "Calibration curve", fields: [["x", "Reference concentration column", ["standard", "concentration", "x"]],
    ["y", "Signal column", ["signal", "response", "y"]]], xunit: "Concentration unit", yunit: "Signal unit", requireUnits: true,
    options: [["unknownSignal", "Signal to estimate (optional)", false]] },
  stability: { label: "Stability analysis", fields: [time, ["y", "Stability measurement column", ["stability", "assay", "value"]]], time: true, requireUnits: true,
    options: [["lowerLimit", "Lower specification (optional)", false], ["upperLimit", "Upper specification (optional)", false]] },
  pharmacokinetics: { label: "Noncompartmental pharmacokinetics", fields: [time, ["y", "Concentration column", ["concentration", "value"]]],
    time: true, yunit: "Concentration unit", requireUnits: true, options: [["terminalPoints", "Terminal points (3–8)", false]] },
  "meta-analysis": { label: "Reviewed systematic review and meta-analysis", fields: reviewFields },
};

export function initialColumns(method, headers) {
  const result = {};
  for (const [role, , examples] of method.fields) {
    const match = examples.map(value => headers.find(header => header.toLowerCase() === value)).find(Boolean);
    if (match && !Object.values(result).includes(match)) result[role] = match;
  }
  return result;
}

const format = new Intl.NumberFormat(undefined, { maximumSignificantDigits: 7 });
export function statisticNumber(value) {
  return Math.abs(value) > 0 && Math.abs(value) < .0001 ? value.toExponential(3) : format.format(value);
}
