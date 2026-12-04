import { mkdirSync } from "node:fs";
import { join } from "node:path";
import { DatabaseSync } from "node:sqlite";
import { SCIENCE_VECTOR_SIZE } from "../../ai.js";
import { sha256 } from "../jobs.js";
import { createScienceRest } from "../store.js";
import { scientificTerms } from "./plan.js";
import { pythonBridge } from "../../python-bridge.js";

const ttl = 30 * 24 * 60 * 60 * 1000;
const conceptSignature = sha256("science-local-concepts-v1:768");
const cacheKey = item => sha256(item.kind + "\0" + item.text);
export const scopeOf = job => ({ workspace: job.workspace_hash, project: sha256(job.project_id) });

function vector(values) {
  if (typeof values === "string") {
    try { values = JSON.parse(values); } catch { return null; }
  }
  if (!Array.isArray(values) || values.length !== SCIENCE_VECTOR_SIZE
      || values.some(value => !Number.isFinite(value) || Math.abs(value) > 1_000_000)) return null;
  const length = Math.sqrt(values.reduce((sum, value) => sum + value * value, 0));
  return length ? values.map(value => value / length) : null;
}

function conceptVector(text) {
  const terms = scientificTerms(text, true);
  const counts = new Map();
  for (const term of terms) counts.set(term, (counts.get(term) || 0) + 1);
  if (!counts.size) return null;
  const values = Array(SCIENCE_VECTOR_SIZE).fill(0);
  for (const [term, count] of counts) {
    const hash = sha256(term);
    values[Number.parseInt(hash.slice(0, 8), 16) % values.length] += (hash[8] < "8" ? -1 : 1) * (1 + Math.log(count));
  }
  return vector(values);
}

function cosine(a, b) {
  return a.reduce((sum, value, i) => sum + value * b[i], 0);
}

function sqliteCache(directory) {
  let db;
  function open() {
    if (db) return db;
    mkdirSync(directory, { recursive: true, mode: 0o700 });
    db = new DatabaseSync(join(directory, "intelligence-vectors.sqlite"));
    db.exec("PRAGMA journal_mode=WAL; PRAGMA busy_timeout=3000; "
      + "CREATE TABLE IF NOT EXISTS vectors (workspace TEXT NOT NULL, project TEXT NOT NULL, signature TEXT NOT NULL, "
      + "key TEXT NOT NULL, embedding TEXT NOT NULL, written INTEGER NOT NULL, PRIMARY KEY (workspace,project,signature,key)); "
      + "CREATE INDEX IF NOT EXISTS vectors_age ON vectors(workspace,project,written DESC,signature,key)");
    return db;
  }
  return {
    storage: "SQLite",
    async read({ workspace, project }, signature, keys) {
      const query = open().prepare("SELECT embedding FROM vectors WHERE workspace=? AND project=? AND signature=? AND key=? AND written>?");
      const minimum = Date.now() - ttl;
      return new Map(keys.map(key => [key, vector(query.get(workspace, project, signature, key, minimum)?.embedding)]).filter(([, value]) => value));
    },
    async write({ workspace, project }, signature, rows) {
      const connection = open();
      const now = Date.now();
      connection.exec("BEGIN IMMEDIATE");
      try {
        const insert = connection.prepare("INSERT INTO vectors VALUES (?,?,?,?,?,?) ON CONFLICT DO UPDATE SET embedding=excluded.embedding,written=excluded.written");
        for (const [key, values] of rows) insert.run(workspace, project, signature, key, JSON.stringify(values), now);
        connection.prepare("DELETE FROM vectors WHERE workspace=? AND project=? AND (written<=? OR rowid IN "
          + "(SELECT rowid FROM vectors WHERE workspace=? AND project=? ORDER BY written DESC,signature,key LIMIT -1 OFFSET 256))")
          .run(workspace, project, now - ttl, workspace, project);
        connection.exec("COMMIT");
      } catch (failure) {
        connection.exec("ROLLBACK");
        throw failure;
      }
    },
    close() { db?.close(); db = undefined; },
  };
}

function postgrestCache(env, fetchImpl) {
  let rest;
  const api = (...args) => (rest ||= createScienceRest({
    url: env.SUPABASE_URL, key: env.SCIENTIFIC_SUPABASE_SECRET_KEY || "", fetchImpl,
  }))(...args);
  const qualified = (scope, signature) => ({ p_workspace: scope.workspace, p_project: scope.project, p_signature: signature });
  return {
    storage: "PostgreSQL pgvector",
    async read(scope, signature, keys) {
      const rows = await api("zntx_scientific_embeddings", "GET", {
        workspace_hash: "eq." + scope.workspace, project_hash: "eq." + scope.project, signature: "eq." + signature,
        cache_key: "in.(" + keys.join(",") + ")", created_at: "gt." + new Date(Date.now() - ttl).toISOString(),
        select: "cache_key,embedding", limit: 33,
      });
      return new Map(rows.map(row => [row.cache_key, vector(row.embedding)]).filter(([, value]) => value));
    },
    write(scope, signature, rows) {
      return api("rpc/zntx_save_scientific_embeddings", "POST", {}, {
        ...qualified(scope, signature), p_entries: [...rows].map(([key, values]) => ({ key, embedding: JSON.stringify(values) })),
      });
    },
    rank(scope, signature, keys, query) {
      return api("rpc/zntx_rank_scientific_embeddings", "POST", {}, {
        ...qualified(scope, signature), p_keys: keys, p_query: JSON.stringify(query),
      });
    },
  };
}

export function createIntelligenceVectors({ directory, env = process.env, fetchImpl }) {
  const local = sqliteCache(directory);
  const cloud = env.SCIENTIFIC_STORAGE === "supabase" ? postgrestCache(env, fetchImpl) : null;
  return { local, cloud, close: local.close };
}

async function computeVectors(cache, scope, signature, items, generate, signal) {
  const keyed = items.map(item => ({ ...item, key: cacheKey(item) }));
  const unique = new Map(keyed.map(item => [item.key, item]));
  let values, available = true;
  try { values = await cache.read(scope, signature, [...unique.keys()]); }
  catch { values = new Map(); available = false; }
  const misses = [...unique.values()].filter(item => !values.has(item.key));
  const cacheHits = unique.size - misses.length;
  if (misses.length) {
    signal.throwIfAborted();
    const generated = await generate(misses);
    signal.throwIfAborted();
    const insert = new Map();
    misses.forEach((item, i) => {
      if (!generated[i]) return;
      values.set(item.key, generated[i]);
      insert.set(item.key, generated[i]);
    });
    if (available && insert.size) {
      try { await cache.write(scope, signature, insert); }
      catch { available = false; }
    }
  }
  return { keyed, values, cacheHits, available };
}

const tokenize = value => scientificTerms(value, true);
function bm25(query, items) {
  const wanted = [...new Set(tokenize(query))];
  const rows = items.map(item => {
    const title = tokenize(item.title);
    const terms = [...title, ...title, ...tokenize(item.text)];
    const counts = new Map();
    terms.forEach(term => counts.set(term, (counts.get(term) || 0) + 1));
    return { id: item.id, length: terms.length, counts };
  });
  const meanLength = rows.reduce((sum, row) => sum + row.length, 0) / (rows.length || 1) || 1;
  const idf = wanted.map(term => {
    const present = rows.filter(row => row.counts.has(term)).length;
    return [term, Math.log(1 + (rows.length - present + 0.5) / (present + 0.5))];
  });
  return new Map(rows.map(row => [row.id, idf.reduce((sum, [term, weight]) => {
    const tf = row.counts.get(term) || 0;
    return sum + weight * tf * 2.2 / (tf + 1.2 * (0.25 + 0.75 * row.length / meanLength));
  }, 0)]));
}

const ranked = (scores, minimum = 0) => new Map([...scores].filter(([, score]) => score > minimum)
  .sort(([a, x], [b, y]) => y - x || a.localeCompare(b)).map(([id], index) => [id, index + 1]));
const rounded = value => Number(value.toPrecision(8));
const searchItem = (id, text, kind = "document") => ({ id, text, kind });

function vectorScores(data) {
  const [query, ...docs] = data.keyed;
  const embedding = data.values.get(query.key);
  if (!embedding) return new Map();
  return new Map(docs.filter(item => data.values.has(item.key)).map(item => [item.id, cosine(embedding, data.values.get(item.key))]));
}

export function createPythonRanker(env) {
  const bridge = pythonBridge(env);
  if (!bridge) return null;
  return async (query, studies, { embedder, external, scope, signal, recordUsage }) => {
    const items = studies.map(study => ({
      id: study.id, title: study.source.title,
      text: [study.abstract, ...study.passages.map(passage => passage.quote)].filter(Boolean).join("\n").slice(0, 8000),
      publicText: study.publicText || "",
    }));
    const response = await bridge("rank", { query, studies: items, ...scope, external,
      embeddingSignature: external ? embedder.signature : null,
    }, signal);
    const data = await response.json();
    if (!response.ok || !Array.isArray(data?.receipts) || !data?.usage
        || items.some(item => !Number.isFinite(data.ranks?.[item.id]?.fused)))
      throw Object.assign(new Error("Scientific ranking is temporarily unavailable. Please retry."), { status: 503 });
    for (const receipt of data.receipts) await recordUsage(receipt);
    return { rankMap: new Map(Object.entries(data.ranks)), usage: data.usage };
  };
}

export async function hybridRank(query, studies, { caches, embedder, external, scope, signal, recordUsage }) {
  const items = studies.map(study => ({
    id: study.id, title: study.source.title,
    text: [study.abstract, ...study.passages.map(passage => passage.quote)].filter(Boolean).join("\n").slice(0, 8000),
    publicText: study.publicText,
  }));
  const lexical = bm25(query, items);
  const baseQuery = searchItem("query", query, "query");
  const local = await computeVectors(caches.local, scope, conceptSignature,
    [baseQuery, ...items.map(item => searchItem(item.id, [item.title, item.text].join("\n")))],
    async misses => misses.map(item => conceptVector(item.text)), signal);
  const localRanks = ranked(vectorScores(local));
  let semanticRanks = new Map();
  const usage = { external: "off", semanticStorage: null, conceptCacheHits: local.cacheHits, semanticCacheHits: 0, warnings: [] };
  if (!local.available) usage.warnings.push("The local concept cache was unavailable. This run computed vectors in memory.");
  const eligible = items.filter(item => item.publicText);
  if (external) {
    if (!eligible.length) usage.external = "no-public-metadata";
    else {
      try {
        const cache = caches.cloud || caches.local;
        const batch = [baseQuery, ...eligible.map(item => searchItem(item.id, item.publicText))];
        const data = await computeVectors(cache, scope, embedder.signature, batch,
          async misses => (await embedder.embed(misses, signal, recordUsage)).map(vector), signal);
        let scores = vectorScores(data);
        usage.semanticStorage = data.available ? cache.storage : "In memory";
        if (data.available && cache.rank) {
          const [question, ...docs] = data.keyed;
          try {
            const response = await cache.rank(scope, embedder.signature, [...new Set(docs.map(item => item.key))], data.values.get(question.key));
            const keyed = new Map(response.map(row => [row.cache_key, row.similarity]));
            if (docs.every(item => Number.isFinite(keyed.get(item.key)))) {
              scores = new Map(docs.map(item => [item.id, keyed.get(item.key)]));
            } else usage.warnings.push("The SQL rank returned incomplete coverage. This run used its validated in-memory vectors.");
          } catch {
            usage.warnings.push("The SQL rank was unavailable. This run ranked its validated vectors in memory.");
          }
        } else if (!data.available) {
          usage.warnings.push("The semantic cache was unavailable. This run ranked its newly generated vectors in memory.");
        }
        semanticRanks = ranked(scores, -Infinity);
        usage.semanticCacheHits = data.cacheHits;
        usage.external = "used";
      } catch (failure) {
        signal.throwIfAborted();
        if (failure?.code !== "EMBEDDINGS_UNAVAILABLE" && failure?.code !== "AI_NOT_CONFIGURED") throw failure;
        usage.external = "fallback";
        usage.warnings.push("Semantic embeddings were unavailable. This run used keyword and local concept ranking.");
      }
    }
  }
  const lexicalRanks = ranked(lexical);
  const rankMap = new Map(items.map(({ id }) => {
    const bm25Rank = lexicalRanks.get(id) || null;
    const conceptRank = localRanks.get(id) || null;
    const semanticRank = semanticRanks.get(id) || null;
    const rec = (rank, weight = 1) => rank ? weight / (20 + rank) : 0;
    return [id, { keywordScore: rounded(lexical.get(id)), keywordRank: bm25Rank, conceptRank, semanticRank,
      fused: rounded(rec(bm25Rank) + rec(conceptRank) + rec(semanticRank, 0.5)) }];
  }));
  return { rankMap, usage };
}
