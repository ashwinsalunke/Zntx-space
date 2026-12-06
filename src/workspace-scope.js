const WORKSPACE_KEY = "zntx-workspace-token";
const PRACTICE_KEY = "scrapetx-practice-v1";
const TOKEN = /^[a-f0-9]{64}$/;
const PROJECT = /^[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}$/;
const DEMOS = new Set(["literature", "formulation", "chemistry"]);
let requestPractice;
let betaUser;

export const betaAccount = () => betaUser;
export function configureBetaAccount(account) {
  betaUser = account;
}

const practiceKey = () => PRACTICE_KEY + (betaUser ? ":" + betaUser.id : "");

export function randomWorkspaceToken() {
  return Array.from(crypto.getRandomValues(new Uint8Array(32)), byte => byte.toString(16).padStart(2, "0")).join("");
}

function validRun(run) {
  return run && DEMOS.has(run.demo) && PROJECT.test(run.project) && TOKEN.test(run.workspace)
    && typeof run.createdAt === "string" && Number.isFinite(Date.parse(run.createdAt));
}

function practiceState() {
  let state;
  try { state = JSON.parse(sessionStorage.getItem(practiceKey())); } catch { /* Discard invalid metadata. */ }
  return { active: state?.active || "", runs: Array.isArray(state?.runs) ? state.runs.filter(validRun) : [] };
}

export function practiceRun() {
  const { active, runs } = practiceState();
  if (!active) return null;
  const run = runs.find(item => item.project === active);
  if (!run) throw new Error("This practice copy is unavailable. Open Getting started in a new tab.");
  return run;
}

export function practiceCopies() {
  return practiceState().runs.toReversed().map(({ demo, project, createdAt }) => ({ demo, project, createdAt }));
}

export function startPractice(demo) {
  if (!DEMOS.has(demo)) throw new Error("Choose a demonstration project.");
  const state = practiceState();
  const run = { demo, project: crypto.randomUUID(), workspace: randomWorkspaceToken(), createdAt: new Date().toISOString() };
  sessionStorage.setItem(practiceKey(), JSON.stringify({ active: run.project, runs: [...state.runs, run] }));
  return run;
}

export function openPractice(project) {
  const state = practiceState();
  if (!state.runs.some(item => item.project === project)) throw new Error("This practice copy is unavailable.");
  sessionStorage.setItem(practiceKey(), JSON.stringify({ ...state, active: project }));
}

export function exitPractice() {
  const state = practiceState();
  sessionStorage.setItem(practiceKey(), JSON.stringify({ ...state, active: "" }));
}

function practiceForPage() {
  // A departing page can still finish an autosave under the workspace that opened it.
  if (requestPractice === undefined) requestPractice = practiceRun();
  return requestPractice;
}

export function workspaceStorage() {
  return betaUser || practiceForPage() ? sessionStorage : localStorage;
}

export function getWorkspaceToken() {
  return practiceForPage()?.workspace || (betaUser ? "beta-" + betaUser.id : localStorage.getItem(WORKSPACE_KEY) || "");
}

export function requireWorkspaceToken() {
  const stored = getWorkspaceToken();
  if (TOKEN.test(stored)) return stored;
  const token = randomWorkspaceToken();
  localStorage.setItem(WORKSPACE_KEY, token);
  return token;
}

export function workspaceHeaders() {
  if (!betaUser) return { "X-Workspace-Token": requireWorkspaceToken() };
  const run = practiceForPage();
  return run ? { "X-Scrapetx-Practice": run.project } : {};
}

export function clearBetaBrowserState() {
  if (!betaUser) return;
  const owned = practiceState().runs;
  const keys = ["beta-" + betaUser.id, ...owned.flatMap(run => [run.workspace, run.project])];
  sessionStorage.removeItem(practiceKey());
  for (const key of Object.keys(sessionStorage)) {
    if (keys.some(part => key.includes(part))) sessionStorage.removeItem(key);
  }
}
