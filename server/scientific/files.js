import { mkdir, readFile, rename, rm, writeFile } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import { extname, join } from "node:path";
import { imageSize } from "image-size";
import { SCIENCE_FILE_BYTES, SCIENCE_FILE_TYPES, SCIENCE_MAX_FILES } from "../../shared/scientific-data.js";
import { sha256 } from "./jobs.js";
import { scienceFailure } from "./store.js";

const BASE64 = /^[a-zA-Z0-9+/]+={0,2}$/;
const HASH = /^[a-f0-9]{64}$/;

export function decodeScientificBytes(data, maxBytes) {
  if (typeof data !== "string" || !data.length || data.length > Math.ceil(maxBytes / 3) * 4
      || data.length % 4 !== 0 || !BASE64.test(data))
    throw scienceFailure("The file encoding is invalid or exceeds the file limit.", 413);
  const bytes = Buffer.from(data, "base64");
  if (bytes.length > maxBytes || bytes.toString("base64") !== data)
    throw scienceFailure("The file encoding is invalid or exceeds the file limit.", 413);
  return bytes;
}

export function validateRaster(bytes, mediaType, maxPixels = 8_000_000) {
  let metadata;
  try { metadata = imageSize(bytes); } catch { /* Use the same error for unsupported and broken files. */ }
  const expected = mediaType === "image/png" ? "png" : mediaType === "image/jpeg" ? "jpg" : null;
  if (!metadata?.width || !metadata.height || expected !== metadata.type || metadata.width * metadata.height > maxPixels)
    throw scienceFailure("Supply a valid PNG or JPEG within the image size limit.", 415);
  return { width: metadata.width, height: metadata.height };
}

function validateFile(name, data, available) {
  if (typeof name !== "string" || name.length > 160 || /[/\\\u0000-\u001f\u007f]/.test(name))
    throw scienceFailure("Use plain file names of up to 160 characters.");
  const suffix = extname(name).toLowerCase();
  const mediaType = SCIENCE_FILE_TYPES[suffix];
  if (!mediaType) throw scienceFailure("Choose JATS XML, PDF, CSV, TSV, PNG or JPEG files.", 415);
  const bytes = decodeScientificBytes(data, available);
  if (mediaType === "application/pdf" && !bytes.subarray(0, 5).equals(Buffer.from("%PDF-")))
    throw scienceFailure("The uploaded file is not a PDF.", 415);
  if (mediaType.startsWith("image/")) validateRaster(bytes, mediaType);
  return { name, mediaType, data, sha256: sha256(bytes), size: bytes.length };
}

export function scientificBundle(value) {
  if (!Array.isArray(value) || !value.length || value.length > SCIENCE_MAX_FILES)
    throw scienceFailure("Choose between one and eight source files.");
  const names = new Set();
  const files = [];
  let size = 0;
  // Sorting makes retries with a different selection order hit the same cache.
  for (const entry of [...value].sort((a, b) => String(a?.name ?? "").localeCompare(String(b?.name ?? "")))) {
    const file = validateFile(entry?.name, entry?.data, SCIENCE_FILE_BYTES - size);
    const key = file.name.toLowerCase();
    if (names.has(key)) throw scienceFailure("Use distinct file names for supplementary attachments.");
    names.add(key);
    size += file.size;
    files.push({ ...file, id: "file-" + (files.length + 1) });
  }
  const count = mediaType => files.filter(file => file.mediaType === mediaType).length;
  if (count("application/xml") > 1 || count("application/pdf") > 1)
    throw scienceFailure("Use one article with its supplementary files, or upload standalone figures or datasets.");
  const manifest = files.map(({ data: _data, ...entry }) => entry);
  return { files, manifest, size };
}

export function createScientificFiles(directory) {
  function location(row) {
    if (!HASH.test(row.workspace_hash) || !HASH.test(row.id)) throw Error("Invalid scientific storage path.");
    const folder = join(directory, "originals", row.workspace_hash);
    return { folder, destination: join(folder, row.id + ".json") };
  }
  return {
    async save(row, files) {
      const { folder, destination } = location(row);
      await mkdir(folder, { recursive: true, mode: 0o700 });
      const staged = join(folder, "." + randomUUID() + ".tmp");
      try {
        await writeFile(staged, JSON.stringify(files.map(({ id, name, data }) => ({ id, name, data }))), { mode: 0o600, flag: "wx", flush: true });
        await rename(staged, destination);
      } finally {
        await rm(staged, { force: true }).catch(() => {});
      }
    },
    async load(row) {
      try {
        const stored = await readFile(location(row).destination);
        if (stored.length > 12 * 1024 * 1024) throw Error();
        const files = JSON.parse(stored);
        if (!Array.isArray(files) || files.length !== row.input.files.length) throw Error();
        for (const [i, file] of files.entries()) {
          const input = row.input.files[i];
          if (file.id !== input.id || file.name !== input.name
              || sha256(decodeScientificBytes(file.data, input.size)) !== input.sha256) throw Error();
        }
        return files;
      } catch {
        throw scienceFailure("The original file bundle is missing or no longer matches its stored digest.", 503);
      }
    },
  };
}
