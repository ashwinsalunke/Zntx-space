const SPREADSHEET_PREFIX = /^[\s\uFEFF]*[=+\-@＝＋－＠\t\r\n]/;
const SIGNED_NUMBER = /^[+-](?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?$/i;

export function csvCell(value) {
  const raw = String(value ?? "");
  const numeric = SIGNED_NUMBER.test(raw) && raw === raw.trim() && Number.isFinite(Number(raw));
  // Quote every field and keep formula-like text inert on import into a spreadsheet.
  const safe = !numeric && SPREADSHEET_PREFIX.test(raw) ? "'" + raw : raw;
  return '"' + safe.replaceAll('"', '""') + '"';
}
