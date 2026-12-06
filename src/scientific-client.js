import { getWorkspaceToken } from "./workspace-scope.js";
import { useEffect, useState } from "react";
import { api } from "./lib.js";
import { SCIENCE_FILE_BYTES, SCIENCE_MAX_FILES, SCIENCE_UPLOAD_TYPE } from "../shared/scientific-data.js";

export const scientificPath = (id, tab) => "/scientific-report?" + new URLSearchParams(tab ? { job: id, tab } : { job: id });
export const jobPath = id => "/api/scientific/jobs/" + encodeURIComponent(id);
export const pendingJob = job => job?.status === "queued" || job?.status === "running";

export function scienceFilePath(id, file) {
  return jobPath(id) + "/files/" + encodeURIComponent(file);
}

export async function scienceFile(id, file, signal) {
  const response = await fetch(scienceFilePath(id, file), {
    signal, headers: { "X-Workspace-Token": getWorkspaceToken() || "" },
  });
  if (!response.ok) {
    const data = await response.json().catch(() => ({}));
    throw Error(data.error || "This file could not be loaded.");
  }
  return response.blob();
}

const readData = file => new Promise((resolve, reject) => {
  const reader = new FileReader();
  reader.onload = () => resolve({ name: file.name, data: reader.result.split(",", 2)[1] });
  reader.onerror = () => reject(Error("A selected file could not be read."));
  reader.readAsDataURL(file);
});

export async function submitScientificFiles(files, projectId, signal) {
  if (!files.length || files.length > SCIENCE_MAX_FILES || files.reduce((sum, file) => sum + file.size, 0) > SCIENCE_FILE_BYTES)
    throw Error("Choose up to eight files with a combined size of 8 MiB or less.");
  return api("/api/scientific/documents", {
    projectId, method: "POST", signal, headers: { "Content-Type": SCIENCE_UPLOAD_TYPE },
    body: JSON.stringify({ authorized: true, files: await Promise.all(files.map(readData)) }),
  });
}

const still = () => false;
export const pendingJobs = data => data?.jobs.some(pendingJob);

export function useScienceQuery(path, projectId, refresh, poll = still, request = api) {
  const key = path + "|" + projectId;
  const [state, setState] = useState({ key, data: null, error: "" });
  useEffect(() => {
    if (!path) return;
    const controller = new AbortController();
    let timer;
    let previouslyPending = false;
    async function load() {
      try {
        const data = await request(path, { projectId, signal: controller.signal });
        if (controller.signal.aborted) return;
        setState({ key, data, error: "" });
        previouslyPending = poll(data);
        if (previouslyPending) timer = setTimeout(load, 1600);
      } catch (error) {
        if (controller.signal.aborted) return;
        const changedAccess = [401, 403, 404].includes(error.status);
        setState(previous => ({ key, data: previous.key === key && !changedAccess ? previous.data : null, error: error.message }));
        if (previouslyPending) timer = setTimeout(load, 5000);
      }
    }
    load();
    return () => { controller.abort(); clearTimeout(timer); };
  }, [key, path, projectId, refresh, poll, request]);
  return state.key === key ? state : { data: null, error: "" };
}

export function useSourceAsset(jobId, fileId, revision = "") {
  const key = jobId + "|" + fileId + "|" + revision;
  const [state, setState] = useState({ key, url: "", error: "" });
  useEffect(() => {
    if (!jobId || !fileId) return;
    const controller = new AbortController();
    let url = "";
    scienceFile(jobId, fileId, controller.signal)
      .then(blob => {
        if (controller.signal.aborted) return;
        url = URL.createObjectURL(blob);
        setState({ key, url, error: "" });
      })
      .catch(error => { if (!controller.signal.aborted) setState({ key, url: "", error: error.message }); });
    return () => { controller.abort(); if (url) URL.revokeObjectURL(url); };
  }, [key, jobId, fileId]);
  return state.key === key ? state : { url: "", error: "" };
}
