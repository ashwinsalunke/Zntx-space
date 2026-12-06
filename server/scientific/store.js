import { DatabaseSync } from "node:sqlite";
import { mkdirSync } from "node:fs";
import { join } from "node:path";

const TABLE = "zntx_scientific_jobs";
const SUMMARY = "id,project_id,kind,title,status,stage,progress,attempt,created_at,updated_at,error";
const MUTABLE = new Set(["title", "status", "stage", "progress", "attempt", "lease_until", "result", "error", "usage_log"]);
export const SCIENCE_MAX_JOBS = 300;
export const SCIENCE_MAX_WORKSPACE_JOBS = 70;

const sqliteSchema = "CREATE TABLE IF NOT EXISTS " + TABLE + " ("
  + "workspace_hash TEXT NOT NULL,id TEXT NOT NULL,project_id TEXT NOT NULL,kind TEXT NOT NULL,title TEXT NOT NULL,"
  + "status TEXT NOT NULL,stage TEXT NOT NULL,progress INTEGER NOT NULL,attempt INTEGER NOT NULL,revision INTEGER NOT NULL,"
  + "input_bytes INTEGER NOT NULL,input TEXT NOT NULL,result TEXT,error TEXT,lease_until TEXT,parent_id TEXT,usage_log TEXT NOT NULL DEFAULT '[]',"
  + "created_at TEXT NOT NULL,updated_at TEXT NOT NULL,PRIMARY KEY(workspace_hash,id),"
  + "CHECK ((status='running')=(lease_until IS NOT NULL)),CHECK ((status='completed')=(result IS NOT NULL))"
  + ");"
  + "CREATE INDEX IF NOT EXISTS scientific_project ON " + TABLE + "(workspace_hash,project_id,updated_at DESC);"
  + "CREATE INDEX IF NOT EXISTS scientific_queue ON " + TABLE + "(created_at) WHERE status='queued';"
  + "CREATE INDEX IF NOT EXISTS scientific_lease ON " + TABLE + "(lease_until) WHERE status='running';";

export function scienceFailure(message, status = 400) {
  return Object.assign(new Error(message), { status });
}

const jsonFields = new Set(["input", "result", "usage_log"]);
const projectedJson = ["attachments", "source"];
const toSql = (field, value) => jsonFields.has(field) && value !== null ? JSON.stringify(value) : value;

function fromSql(row) {
  if (!row) return null;
  const restored = { ...row };
  for (const field of [...jsonFields, ...projectedJson]) {
    if (typeof restored[field] === "string") restored[field] = JSON.parse(restored[field]);
  }
  return restored;
}

function sqliteOperations(directory) {
  let db;
  function open() {
    if (!db) {
      mkdirSync(directory, { recursive: true, mode: 0o700 });
      db = new DatabaseSync(join(directory, "jobs.sqlite"));
      db.exec("PRAGMA journal_mode=WAL; PRAGMA busy_timeout=3000; " + sqliteSchema);
      db.exec("BEGIN IMMEDIATE");
      try {
        const columns = new Set(db.prepare("PRAGMA table_info(" + TABLE + ")").all().map(column => column.name));
        if (!columns.has("parent_id")) db.exec("ALTER TABLE " + TABLE + " ADD COLUMN parent_id TEXT");
        if (!columns.has("usage_log")) db.exec("ALTER TABLE " + TABLE + " ADD COLUMN usage_log TEXT NOT NULL DEFAULT '[]'");
        db.exec("CREATE INDEX IF NOT EXISTS scientific_parent ON " + TABLE + "(workspace_hash,parent_id,project_id,created_at DESC) WHERE parent_id IS NOT NULL; COMMIT");
      } catch (error) {
        db.exec("ROLLBACK");
        db.close();
        db = undefined;
        throw error;
      }
    }
    return db;
  }
  const all = (sql, ...args) => open().prepare(sql).all(...args).map(fromSql);
  const one = (sql, ...args) => fromSql(open().prepare(sql).get(...args));
  return {
    get: (workspace, id) => one("SELECT * FROM " + TABLE + " WHERE workspace_hash=? AND id=?", workspace, id),
    list: (workspace, project) => all("SELECT " + SUMMARY + " FROM " + TABLE + " WHERE workspace_hash=? AND project_id=? ORDER BY updated_at DESC LIMIT " + SCIENCE_MAX_WORKSPACE_JOBS, workspace, project),
    children: (workspace, project, parent) => all("SELECT " + SUMMARY + ",parent_id FROM " + TABLE + " WHERE workspace_hash=? AND project_id=? AND parent_id=? ORDER BY created_at DESC LIMIT " + SCIENCE_MAX_WORKSPACE_JOBS, workspace, project, parent),
    figures: (workspace, project, parent) => all("SELECT " + SUMMARY + ",parent_id,json_extract(result,'$.attachments') AS attachments,json_extract(result,'$.source') AS source FROM " + TABLE
      + " WHERE workspace_hash=? AND project_id=? AND parent_id=? AND kind='figure' ORDER BY updated_at DESC LIMIT " + SCIENCE_MAX_WORKSPACE_JOBS, workspace, project, parent),
    usage: () => all("SELECT workspace_hash,status,input_bytes FROM " + TABLE + " LIMIT " + (SCIENCE_MAX_JOBS + 1)),
    queued: (limit, skip = "") => all("SELECT * FROM " + TABLE
      + " WHERE status='queued' AND kind NOT IN (?,'knowledge-graph') ORDER BY created_at,id LIMIT ?", skip, limit),
    expired: (timestamp, skip = "") => all("SELECT * FROM " + TABLE
      + " WHERE status='running' AND lease_until<=? AND kind NOT IN (?,'knowledge-graph') ORDER BY lease_until LIMIT 12", timestamp, skip),
    create: (row) => {
      const fields = Object.keys(row);
      return one("INSERT INTO " + TABLE + " (" + fields.join(",") + ") VALUES (" + fields.map(() => "?").join(",")
        + ") ON CONFLICT (workspace_hash,id) DO NOTHING RETURNING *",
      ...fields.map(field => toSql(field, row[field])));
    },
    patch: (row, delta) => {
      const fields = Object.keys(delta);
      return one("UPDATE " + TABLE + " SET " + fields.map(field => field + "=?").join(",")
        + " WHERE workspace_hash=? AND id=? AND revision=? RETURNING *",
      ...fields.map(field => toSql(field, delta[field])), row.workspace_hash, row.id, row.revision);
    },
    close: () => { db?.close(); db = undefined; },
  };
}

export function createScienceRest({ url, key, fetchImpl = globalThis.fetch }) {
  const base = new URL(url);
  const localHttp = base.protocol === "http:" && ["127.0.0.1", "localhost", "[::1]", "kong"].includes(base.hostname);
  if ((!localHttp && base.protocol !== "https:") || base.username || base.password || base.pathname !== "/" || base.search || base.hash
      || !/^sb_secret_[A-Za-z0-9_-]{16,}$/.test(key)) {
    throw scienceFailure("Configure the scientific Supabase URL and a server-only secret key.", 503);
  }
  return async function rest(path, method, query = {}, body, prefer = "return=representation") {
    const target = new URL("/rest/v1/" + path, base);
    target.search = new URLSearchParams(query);
    let response;
    try {
      response = await fetchImpl(target, {
        method, redirect: "error", signal: AbortSignal.timeout(8000),
        headers: { apikey: key, "Content-Type": "application/json", Prefer: prefer },
        body: body ? JSON.stringify(body) : undefined,
      });
      if (response.ok) return await response.json();
      await response.body?.cancel();
    } catch {
      throw scienceFailure("Scientific job storage could not be reached. Retry shortly.", 503);
    }
    throw scienceFailure(response.status === 404
      ? "Apply the scientific migrations before using Supabase scientific storage."
      : "Scientific storage rejected the operation. Check the private storage settings.", 503);
  }
}

function cloudOperations(options) {
  const rest = createScienceRest(options);
  const request = (...args) => rest(TABLE, ...args);
  const scoped = (workspace, id) => ({ workspace_hash: "eq." + workspace, id: "eq." + id });
  return {
    get: async (workspace, id) => (await request("GET", { ...scoped(workspace, id), limit: 1 }))[0] || null,
    list: (workspace, project) => request("GET", {
      workspace_hash: "eq." + workspace, project_id: "eq." + project,
      select: SUMMARY, order: "updated_at.desc", limit: SCIENCE_MAX_WORKSPACE_JOBS,
    }),
    children: (workspace, project, parent) => request("GET", {
      workspace_hash: "eq." + workspace, project_id: "eq." + project, parent_id: "eq." + parent,
      select: SUMMARY + ",parent_id", order: "created_at.desc", limit: SCIENCE_MAX_WORKSPACE_JOBS,
    }),
    figures: (workspace, project, parent) => request("GET", {
      workspace_hash: "eq." + workspace, project_id: "eq." + project, parent_id: "eq." + parent, kind: "eq.figure",
      select: SUMMARY + ",parent_id,attachments:result->attachments,source:result->source",
      order: "updated_at.desc", limit: SCIENCE_MAX_WORKSPACE_JOBS,
    }),
    usage: () => request("GET", { select: "workspace_hash,status,input_bytes", limit: SCIENCE_MAX_JOBS + 1 }),
    queued: (limit, skip) => request("GET", { status: "eq.queued", kind: skip ? "not.in.(knowledge-graph," + skip + ")" : "neq.knowledge-graph",
      order: "created_at.asc,id.asc", limit }),
    expired: (timestamp, skip) => request("GET", { status: "eq.running", kind: skip ? "not.in.(knowledge-graph," + skip + ")" : "neq.knowledge-graph",
      lease_until: "lte." + timestamp, order: "lease_until.asc", limit: 12 }),
    create: async (row) => (await request("POST", { on_conflict: "workspace_hash,id" }, row,
      "resolution=ignore-duplicates,return=representation"))[0] || null,
    patch: async (row, delta) => (await request("PATCH", {
      ...scoped(row.workspace_hash, row.id), revision: "eq." + row.revision,
    }, delta))[0] || null,
    close() {},
  };
}

export function createScientificStore({ directory, env = process.env, fetchImpl = globalThis.fetch }) {
  const mode = env.SCIENTIFIC_STORAGE || "sqlite";
  let operations;
  function initialize() {
    if (!["sqlite", "supabase"].includes(mode)) throw scienceFailure("SCIENTIFIC_STORAGE must be sqlite or supabase.", 503);
    return operations ||= mode === "sqlite"
      ? sqliteOperations(directory)
      : cloudOperations({ url: env.SUPABASE_URL || "https://invalid.invalid", key: env.SCIENTIFIC_SUPABASE_SECRET_KEY || "", fetchImpl });
  }
  return {
    mode,
    get: (...args) => initialize().get(...args),
    list: (...args) => initialize().list(...args),
    children: (...args) => initialize().children(...args),
    figures: (...args) => initialize().figures(...args),
    queued: (...args) => initialize().queued(...args),
    expired: (...args) => initialize().expired(...args),
    usage: () => initialize().usage(),
    close: () => operations?.close(),
    create(row) {
      const time = new Date().toISOString();
      return initialize().create({
        ...row, status: "queued", stage: "Waiting to start", progress: 0, attempt: 0, revision: 0,
        lease_until: null, result: null, error: null, created_at: time, updated_at: time,
      });
    },
    patch(row, delta) {
      if (Object.keys(delta).some(field => !MUTABLE.has(field))) throw Error("Invalid scientific job update.");
      return initialize().patch(row, {
        ...delta, revision: row.revision + 1, updated_at: new Date().toISOString(),
      });
    },
  };
}
