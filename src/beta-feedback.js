const STORAGE_KEY = "scrapetx-beta-feedback-v1";
const MAX_ENTRIES = 50;
export const MAX_MESSAGE = 1500;

export const feedbackCategories = {
  bug: "Bug report",
  accuracy: "Scientific accuracy",
  citation: "Incorrect citation",
  missing: "Missing functionality",
  interface: "Interface difficulty",
  feature: "Feature request",
  satisfaction: "Overall satisfaction",
};

function valid(value) {
  return value && Object.hasOwn(feedbackCategories, value.category)
    && (value.rating === null || Number.isInteger(value.rating) && value.rating >= 1 && value.rating <= 5)
    && typeof value.message === "string" && value.message.length <= MAX_MESSAGE
    && (Boolean(value.message.trim()) || value.category === "satisfaction" && value.rating !== null);
}

export function readBetaFeedback(storage) {
  let entries;
  try {
    entries = JSON.parse(storage.getItem(STORAGE_KEY));
  } catch (error) {
    if (!(error instanceof SyntaxError)) throw error;
  }
  return Array.isArray(entries) ? entries.filter(entry => valid(entry) && typeof entry.id === "string"
    && typeof entry.createdAt === "string" && Number.isFinite(Date.parse(entry.createdAt))).slice(0, MAX_ENTRIES) : [];
}

export function saveBetaFeedback(storage, { category, message, rating }) {
  const entry = { category, message: (message ?? "").trim(), rating: rating ?? null };
  if (!valid(entry)) throw Error("Choose a category and add a note, or rate your overall satisfaction.");
  const previous = readBetaFeedback(storage);
  if (previous.length >= MAX_ENTRIES) throw Error("Download or remove earlier feedback before saving another entry.");
  const next = [{ ...entry, id: crypto.randomUUID(), createdAt: new Date().toISOString() }, ...previous];
  storage.setItem(STORAGE_KEY, JSON.stringify(next));
  return next;
}

export function removeBetaFeedback(storage, id) {
  const next = readBetaFeedback(storage).filter(entry => entry.id !== id);
  storage.setItem(STORAGE_KEY, JSON.stringify(next));
  return next;
}

export function exportBetaFeedback(entries) {
  return JSON.stringify({ feedback: entries.map(({ category, message, rating, createdAt }) => ({
    category, message, rating, createdAt,
  })) }, null, 2);
}
