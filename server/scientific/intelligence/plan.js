import { scienceFailure } from "../store.js";
import { SCIENCE_STUDY_DESIGNS as DESIGNS } from "../../../shared/scientific-data.js";

const concepts = [
  ["randomized controlled trial", "randomised controlled trial", "rct", "rcts"],
  ["systematic review", "systematic literature review"],
  ["hypertension", "high blood pressure"],
  ["cardiovascular disease", "cardiovascular diseases", "cvd"],
  ["chronic kidney disease", "ckd", "chronic renal disease"],
  ["type 2 diabetes", "type 2 diabetes mellitus", "t2dm"],
  ["stroke", "cerebrovascular accident"],
  ["adverse event", "adverse events", "side effects"],
  ["quality of life", "health-related quality of life", "hrqol"],
  ["cohort study", "longitudinal cohort"],
  ["animal rehabilitation", "wildlife rehabilitation"],
  ["photovoltaic", "solar cell"],
  ["antimicrobial resistance", "antibiotic resistance", "amr"],
].map(aliases => ({
  aliases,
  pattern: new RegExp("(?<![\\p{L}\\p{N}])(?:" + [...aliases].sort((a, b) => b.length - a.length).join("|") + ")(?![\\p{L}\\p{N}])", "giu"),
}));

const stop = new Set("a about an and are as at by can do does for from how i in is it of on or the that to was were what which with would study studies research paper papers".split(" "));

export function scientificTerms(value, canonical = false) {
  let text = value.normalize("NFKC").toLowerCase();
  if (canonical) for (const { aliases, pattern } of concepts) text = text.replace(pattern, aliases[0].replaceAll(" ", "_"));
  return (text.match(/[\p{L}\p{N}_]+/gu) || []).filter(term => term.length > 1 && !stop.has(term));
}

export function intelligenceText(value, max, required = false) {
  if ((value === undefined || value === "") && !required) return "";
  if (typeof value !== "string" || value.length > max || /[\u0000-\u001f\u007f]/.test(value) || (required && !value.trim()))
    throw scienceFailure("Check the length and format of the research inputs.");
  return value.trim().replace(/\s+/g, " ");
}

function year(value) {
  if (value === undefined || value === "" || value === null) return null;
  const current = new Date().getUTCFullYear();
  if (!Number.isInteger(value) || value < 1800 || value > current + 1)
    throw scienceFailure("Enter a valid publication year.");
  return value;
}

export function buildIntelligencePlan(input = {}) {
  if (!input || typeof input !== "object" || Array.isArray(input)) throw scienceFailure("Provide a research question.");
  const question = intelligenceText(input.question, 320, true);
  const outcome = intelligenceText(input.outcome, 100);
  const population = intelligenceText(input.population, 100);
  const filters = input.criteria ?? {};
  const designs = filters.designs ?? [];
  if (typeof filters !== "object" || Array.isArray(filters) || !Array.isArray(designs)
      || designs.length > 8 || designs.some(design => typeof design !== "string" || design === "unclear" || !Object.hasOwn(DESIGNS, design))
      || (filters.requireAbstract !== undefined && typeof filters.requireAbstract !== "boolean")
      || (input.searchPublic !== undefined && typeof input.searchPublic !== "boolean"))
    throw scienceFailure("Choose supported study designs and screening settings.");
  const fromYear = year(filters.fromYear);
  const toYear = year(filters.toYear);
  if (fromYear && toYear && fromYear > toYear) throw scienceFailure("The starting year must come before the ending year.");
  if (!scientificTerms(question).length) throw scienceFailure("Enter a specific research question.");
  const focused = [question.replace(/\?+$/, ""), population, outcome].filter(Boolean).join(" ").slice(0, 480);
  const expansions = [];
  let alternate = focused;
  for (const { aliases, pattern } of concepts) {
    const matches = [...focused.matchAll(pattern)];
    const value = matches[0]?.[0];
    if (!value) continue;
    const used = new Set(matches.map(match => match[0].toLowerCase()));
    const replacement = aliases.find(alias => !used.has(alias));
    if (!replacement) continue;
    alternate = alternate.replace(pattern, replacement);
    expansions.push({ term: value, synonym: replacement });
    if (expansions.length === 4) break;
  }
  const queries = [{ query: focused, purpose: "Research question and supplied context" }];
  if (alternate !== focused) queries.push({ query: alternate.slice(0, 480), purpose: "Controlled terminology expansion" });
  return {
    question, population, outcome, searchPublic: input.searchPublic !== false, expansions, queries,
    criteria: { fromYear, toYear, designs: [...new Set(designs)].sort(), requireAbstract: filters.requireAbstract === true },
  };
}
