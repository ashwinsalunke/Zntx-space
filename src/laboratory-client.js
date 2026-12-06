import { getWorkspaceToken } from "./workspace-scope.js";
import { useEffect, useState } from "react";
import { api, download } from "./lib.js";

export const labSession = () => "scrapetx-lab-session:" + getWorkspaceToken();
export const labRoute = project => "/api/lab/projects/" + encodeURIComponent(project);

export function labLocation(project, options = {}) {
  return "/projects?" + new URLSearchParams({ lab: "1", project, ...options });
}

export function labRequest(path, projectId, key, options = {}) {
  return api(path, {
    projectId,
    ...options,
    headers: { ...(key && { "X-Lab-Token": key }), ...options.headers },
  });
}

export function labWrite(call, path, data, method = "POST", signal) {
  return call(path, { method, body: JSON.stringify(data), signal });
}

export function useLabQuery(call, path, refresh = 0) {
  const [state, setState] = useState({});
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    call(path, { signal: controller.signal }).then(data => {
      if (!controller.signal.aborted) setState({ call, path, refresh, data });
    }).catch(failure => {
      if (!controller.signal.aborted) setState({ call, path, refresh, error: failure.message, status: failure.status });
    });
    return () => controller.abort();
  }, [call, path, refresh]);
  return state.path === path && state.call === call && state.refresh === refresh ? state : {};
}

export async function labAsset(path, projectId, key, signal) {
  const response = await fetch(path, {
    signal,
    headers: {
      "X-Workspace-Token": getWorkspaceToken() || "",
      "X-Research-Project": projectId,
      ...(key && { "X-Lab-Token": key }),
    },
  });
  if (!response.ok) throw Error((await response.json().catch(() => ({}))).error || "The export could not be opened.");
  return response;
}

export async function labDownload(path, name, projectId, key, signal) {
  const result = await (await labAsset(path, projectId, key, signal)).blob();
  download(name, result, result.type);
}

export const labStates = {
  draft: "Draft", in_progress: "In progress", completed: "Completed", under_review: "Under review", archived: "Archived",
};

export const labActions = {
  create: "Created", edit: "Edited", observe: "Observation recorded", correct: "Observation corrected",
  submit_design: "Design submitted", start: "Started", complete: "Completed", submit: "Review requested",
  review: "Review decided", reopen: "Reopened", archive: "Archived",
};

export const sourceLabels = {
  paper: "Saved paper", note: "Notebook or note", document: "Scientific document", report: "Scientific report",
  molecule: "Molecular structure", file: "Original file", measurement: "Scientific measurement",
  figure: "Analyzed figure", digitized: "Digitized data", dataset: "Statistical dataset", analysis: "Statistical analysis",
  graph: "Knowledge graph", snapshot: "Graph snapshot", entity: "Graph chemical identity or paper", reference: "Reference URL",
};

export function labDate(value) {
  return new Date(value).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}

export function labStatus(record) {
  if (record.kind === "protocol" && record.status === "completed") return "Reviewed";
  return labStates[record.status] || record.status;
}
