import prisma from "../fixtures/beta/prisma-2020-excerpt.xml?raw";
import prismaS from "../fixtures/beta/prisma-s-excerpt.xml?raw";
import release from "../fixtures/beta/synthetic-release.csv?raw";
import classifications from "../fixtures/beta/methylxanthine-classification.tsv?raw";
import { api } from "./lib.js";
import { jobPath, scientificPath, submitScientificFiles } from "./scientific-client.js";
import { labLocation, labRequest, labRoute, labSession } from "./laboratory-client.js";
import { getWorkspaceToken } from "./workspace-scope.js";

export const demos = {
  literature: {
    title: "From papers to evidence",
    label: "Open-access excerpts",
    question: "How do PRISMA 2020 and PRISMA-S describe their reporting checklists?",
    description: "Compare two published reporting guidelines, trace a statement to its exact passage, and export the evidence.",
    tasks: ["Inspect the two document passages in Literature.", "In Study comparison, open the PRISMA-S evidence and check the statement against the original article.", "Export the report or the evidence run."],
    sources: [
      ["PRISMA 2020", "https://doi.org/10.1371/journal.pmed.1003583"],
      ["PRISMA-S", "https://doi.org/10.1186/s13643-020-01542-z"],
    ],
  },
  formulation: {
    title: "Formulation and release",
    label: "Synthetic teaching data",
    question: "What does the example release profile show, and how is formulation mass balance calculated?",
    description: "Open a draft formulation and fit several release models to a synthetic time series. Follow the chart back to the source rows.",
    tasks: ["Open Formulation and inspect the ingredient amounts and calculated weight fractions.", "Compare the fitted release models in Statistics.", "Inspect an observed source row before exporting the analysis."],
    sources: [],
  },
  chemistry: {
    title: "Molecules and their evidence",
    label: "Public chemical records",
    question: "What do the reference records and published classification say about caffeine and theobromine?",
    description: "Compare two reference structures and trace their shared class in the Knowledge Graph.",
    tasks: ["Compare the calculated formulas and structures in Chemistry.", "Search for Caffeine in the graph and expand the methylxanthines node.", "Inspect a classification edge and open its original evidence."],
    sources: [
      ["Caffeine · PubChem", "https://pubchem.ncbi.nlm.nih.gov/compound/2519"],
      ["Theobromine · PubChem", "https://pubchem.ncbi.nlm.nih.gov/compound/5429"],
      ["Classification in Figure 1", "https://pmc.ncbi.nlm.nih.gov/articles/PMC6273298/#molecules-21-00974-f001"],
    ],
  },
};

const fixture = (name, content) => new File([content], name);
const receiptKey = project => "scrapetx-demo-result-v1:" + project;
const jobId = /^[a-f0-9]{64}$/;
const extraIds = { literature: ["intelligence"], formulation: ["analysis", "dataset"], chemistry: ["graph"] };

export function demoReceipt(run) {
  try {
    const saved = JSON.parse(sessionStorage.getItem(receiptKey(run.project)));
    return ["report", ...extraIds[run.demo]].every(key => jobId.test(saved?.[key] || "")) ? saved : null;
  } catch {
    return null;
  }
}

export function demoLinks(run, receipt) {
  if (run.demo === "literature") return [
    ["Open literature report", scientificPath(receipt.report, "literature")],
    ["Review evidence", scientificPath(receipt.intelligence, "studies")],
  ];
  if (run.demo === "formulation") return [
    ["Open statistics", scientificPath(receipt.report, "statistics") + "&" + new URLSearchParams({
      dataset: receipt.dataset, analysis: receipt.analysis,
    })],
    ["Open formulation", labLocation(run.project, { record: run.project.replaceAll("-", "") })],
  ];
  return [
    ["Explore knowledge graph", scientificPath(receipt.report, "knowledge-graph") + "&" + new URLSearchParams({ version: receipt.graph })],
    ["Compare structures", scientificPath(receipt.report, "chemistry")],
  ];
}

function waitForPoll(signal) {
  return new Promise((resolve, reject) => {
    signal.throwIfAborted();
    const timer = setTimeout(() => {
      signal.removeEventListener("abort", abort);
      resolve();
    }, 650);
    function abort() {
      clearTimeout(timer);
      reject(signal.reason);
    }
    signal.addEventListener("abort", abort, { once: true });
  });
}

export async function buildDemo(run, progress, pageSignal) {
  if (getWorkspaceToken() !== run.workspace) throw Error("Reopen this practice copy before building its report.");
  const demo = demos[run.demo];
  const signal = AbortSignal.any([pageSignal, AbortSignal.timeout(120_000)]);
  const scope = { projectId: run.project, signal };
  const read = path => api(path, scope);
  const submit = (path, body) => api(path, { ...scope, method: "POST", body: JSON.stringify(body) });
  async function complete(job) {
    for (;;) {
      signal.throwIfAborted();
      const current = await read(jobPath(job.id));
      if (current.status === "completed") return current;
      if (current.status !== "queued" && current.status !== "running") {
        throw Error(current.error || "A scientific job stopped. Open Scientific Report to inspect the job.");
      }
      await waitForPoll(signal);
    }
  }
  const documents = files => Promise.all(files.map(async file =>
    (await complete(await submitScientificFiles([file], run.project, signal))).id));
  const makeReport = async (title, documentIds, moleculeIds = []) =>
    (await complete(await submit("/api/scientific/reports", { title, documentIds, moleculeIds, aiMode: "off" }))).id;
  const projectPath = "/api/records/projects/" + run.project;
  progress("Checking the scientific tools…");
  const status = await read("/api/scientific/status");
  if (!status.ready) throw Error("Start the local scientific service, then retry this practice project.");
  if (run.demo === "chemistry" && !status.features?.rdkit) throw Error("This practice project needs RDKit in the scientific service.");
  try {
    await api(projectPath, { projectId: "", signal });
  } catch (error) {
    if (error.status !== 404) throw error;
    await api(projectPath, { projectId: "", signal, method: "PUT", body: JSON.stringify({
      id: run.project, type: "research-project", title: demo.title + " · Practice", question: demo.question,
      createdAt: run.createdAt, papers: {},
    }) });
  }
  let receipt;
  if (run.demo === "literature") {
    progress("Extracting passages and building the literature report…");
    const ids = await documents([fixture("prisma-2020-excerpt.xml", prisma), fixture("prisma-s-excerpt.xml", prismaS)]);
    const report = await makeReport("PRISMA guidelines · Practice", ids);
    progress("Matching statements to the supplied evidence…");
    const intelligence = await complete(await submit(jobPath(report) + "/intelligence", {
      question: demo.question, searchPublic: false, semanticMode: "local", shareWithAi: false,
    }));
    receipt = { report, intelligence: intelligence.id };
  } else if (run.demo === "formulation") {
    progress("Loading the synthetic release profile…");
    const file = fixture("synthetic-release.csv", release);
    const report = await makeReport("Synthetic release profile · Practice", await documents([file]));
    const stats = "/api/scientific/statistics/" + report;
    const dataset = await submit(stats + "/datasets", {
      source: "upload", name: file.name, authorized: true, data: btoa(release),
    });
    progress("Fitting the release models and checking the mass balance…");
    const analysis = await submit(stats + "/analyses", { datasetId: dataset.id, spec: {
      method: "dissolution", columns: { x: "time_min", y: "released_percent" }, units: { x: "min", y: "%" },
    } });
    let key = sessionStorage.getItem(labSession());
    if (!key) {
      const identity = await submit("/api/lab/identity/bootstrap", { label: "Practice researcher" });
      key = identity.key;
      sessionStorage.setItem(labSession(), key);
    }
    const path = labRoute(run.project) + "/records";
    const id = run.project.replaceAll("-", "");
    const lab = (route, options) => labRequest(route, run.project, key, { ...options, signal });
    try {
      await lab(path + "/" + id);
    } catch (error) {
      if (error.status !== 404) throw error;
      await lab(path, { method: "POST", body: JSON.stringify({
        id, kind: "formulation", title: "Synthetic teaching formulation",
        data: { composition: { batchSize: { amount: "20", unit: "g" }, ingredients: [
          { name: "Inert optical tracer", role: "Active ingredient", amount: "2000", unit: "mg" },
          { name: "Reference beads", role: "Excipient", amount: "18", unit: "g" },
        ] }, links: [{ kind: "analysis", id: analysis.id, parentId: report }] },
      }) });
    }
    receipt = { report, dataset: dataset.id, analysis: analysis.id };
  } else {
    progress("Calculating structure properties with RDKit…");
    const molecules = await Promise.all([
      { label: "Caffeine", smiles: "CN1C=NC2=C1C(=O)N(C(=O)N2C)C" },
      { label: "Theobromine", smiles: "CN1C=NC2=C1C(=O)NC(=O)N2C" },
    ].map(async molecule => (await complete(await submit("/api/scientific/molecules", molecule))).id));
    const ids = await documents([fixture("methylxanthine-classification.tsv", classifications)]);
    const report = await makeReport("Methylxanthine identities · Practice", ids, molecules);
    progress("Building the graph and attaching published evidence…");
    const graph = await complete(await submit("/api/scientific/knowledge-graph/" + report + "/versions", {}));
    receipt = { report, graph: graph.id };
  }
  sessionStorage.setItem(receiptKey(run.project), JSON.stringify(receipt));
  return receipt;
}
