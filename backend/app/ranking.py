import asyncio
import json
import math
import re
import sqlite3
import time
from collections import Counter
from contextlib import closing
from datetime import datetime, timedelta, timezone

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .ai import private_credential, usage_estimate
from .core import APIError, compact_json, request_json, sha256, while_connected
from .intelligence import scientific_terms
from .science_storage import ScientificRest

SIZE = 768
TTL = 30 * 24 * 60 * 60 * 1000
CONCEPT_SIGNATURE = sha256("science-local-concepts-v1:768")
HEX_ID = re.compile(r"[a-f0-9]{64}\Z")
VECTOR_SCHEMA = """
CREATE TABLE IF NOT EXISTS vectors(
  workspace TEXT NOT NULL, project TEXT NOT NULL, signature TEXT NOT NULL, key TEXT NOT NULL,
  embedding TEXT NOT NULL, written INTEGER NOT NULL, PRIMARY KEY (workspace,project,signature,key)
);
CREATE INDEX IF NOT EXISTS vectors_age ON vectors(workspace,project,written DESC,signature,key);
"""


class Candidate(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    id: str = Field(min_length=1, max_length=128)
    title: str = Field(max_length=600)
    text: str = Field(max_length=8000)
    publicText: str = Field(max_length=3200)


class RankRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    workspace: str
    project: str
    query: str = Field(min_length=1, max_length=480)
    studies: list[Candidate] = Field(max_length=32)
    external: bool
    embeddingSignature: str | None = None


def vector(values):
    if isinstance(values, str):
        try:
            values = json.loads(values)
        except ValueError:
            return None
    if not isinstance(values, list) or len(values) != SIZE or any(
        type(value) not in {int, float} or not -1_000_000 <= value <= 1_000_000 for value in values
    ):
        return None
    length = math.sqrt(sum(value * value for value in values))
    return [value / length for value in values] if length else None


def concept_vector(text):
    counts = Counter(scientific_terms(text, True))
    if not counts:
        return None
    result = [0.] * SIZE
    for term, count in counts.items():
        hashed = sha256(term)
        result[int(hashed[:8], 16) % SIZE] += (-1 if hashed[8] < "8" else 1) * (1 + math.log(count))
    return vector(result)


def bm25(question, candidates):
    wanted = list(dict.fromkeys(scientific_terms(question, True)))
    rows = []
    for item in candidates:
        words = scientific_terms(item.title, True) * 2 + scientific_terms(item.text, True)
        rows.append((item.id, len(words), Counter(words)))
    mean = (sum(row[1] for row in rows) / len(rows)) if rows else 1
    weights = {}
    for term in wanted:
        present = sum(term in row[2] for row in rows)
        weights[term] = math.log(1 + (len(rows) - present + .5) / (present + .5))
    return {identity: sum(weight * counts[term] * 2.2 / (counts[term] + 1.2 * (.25 + .75 * size / (mean or 1)))
                          for term, weight in weights.items()) for identity, size, counts in rows}


def ranking(scores, minimum=0.):
    pairs = sorted(((identity, score) for identity, score in scores.items() if score > minimum),
                   key=lambda row: (-row[1], row[0]))
    return {identity: index for index, (identity, _score) in enumerate(pairs, 1)}


def cache_key(kind, text):
    return sha256(kind + "\0" + text)


class LocalVectors:
    name = "SQLite"

    def __init__(self, directory):
        self.path = directory / "intelligence-vectors.sqlite"
        self.initialized = False
        self.lock = asyncio.Lock()

    async def run(self, action):
        def open_connection():
            with closing(sqlite3.connect(self.path, timeout=3)) as connection, connection:
                return action(connection)
        async with self.lock:
            if not self.initialized:
                self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
                await self.initialize()
        return await asyncio.to_thread(open_connection)

    async def initialize(self):
        def prepare():
            with closing(sqlite3.connect(self.path, timeout=3)) as connection, connection:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.executescript(VECTOR_SCHEMA)
        await asyncio.to_thread(prepare)
        self.initialized = True

    async def read(self, scope, signature, keys):
        minimum = int(time.time() * 1000) - TTL
        query = ("SELECT key,embedding FROM vectors WHERE workspace=? AND project=? AND signature=? AND written>? "
                 "AND key IN (" + ",".join("?" for _ in keys) + ")")
        rows = await self.run(lambda conn: conn.execute(query, (*scope, signature, minimum, *keys)).fetchall())
        return {key: value for key, encoded in rows if (value := vector(encoded))}

    async def write(self, scope, signature, rows):
        now = int(time.time() * 1000)

        def save(connection):
            connection.execute("BEGIN IMMEDIATE")
            connection.executemany("INSERT INTO vectors VALUES(?,?,?,?,?,?) ON CONFLICT DO UPDATE SET embedding=excluded.embedding,written=excluded.written",
                                   [(*scope, signature, key, compact_json(value).decode(), now) for key, value in rows.items()])
            connection.execute("""DELETE FROM vectors WHERE workspace=? AND project=? AND
                                (written<=? OR rowid IN (SELECT rowid FROM vectors WHERE workspace=? AND project=?
                                ORDER BY written DESC,signature,key LIMIT -1 OFFSET 256))""", (*scope, now - TTL, *scope))
        await self.run(save)


class CloudVectors:
    name = "PostgreSQL pgvector"

    def __init__(self, rest):
        self.rest = rest

    @staticmethod
    def parameters(scope, signature):
        return {"p_workspace": scope[0], "p_project": scope[1], "p_signature": signature}

    async def read(self, scope, signature, keys):
        minimum = (datetime.now(timezone.utc) - timedelta(days=30)).isoformat()
        rows = await self.rest.query("zntx_scientific_embeddings", params={
            "workspace_hash": "eq." + scope[0], "project_hash": "eq." + scope[1], "signature": "eq." + signature,
            "cache_key": "in.(" + ",".join(keys) + ")", "created_at": "gt." + minimum, "select": "cache_key,embedding", "limit": 33,
        })
        return {row["cache_key"]: value for row in rows if (value := vector(row["embedding"]))}

    async def write(self, scope, signature, rows):
        await self.rest.query("rpc/zntx_save_scientific_embeddings", "POST", data={
            **self.parameters(scope, signature), "p_entries": [{"key": key, "embedding": compact_json(value).decode()}
                                                               for key, value in rows.items()],
        })

    async def rank(self, scope, signature, keys, query):
        result = await self.rest.query("rpc/zntx_rank_scientific_embeddings", "POST", data={
            **self.parameters(scope, signature), "p_keys": list(dict.fromkeys(keys)), "p_query": compact_json(query).decode(),
        })
        return {row["cache_key"]: row["similarity"] for row in result}


async def vectors(cache, scope, signature, tagged, generate):
    lookup = [(identity, cache_key(kind, text)) for identity, kind, text in tagged]
    unique = {key: (kind, text) for (_, key), (_, kind, text) in zip(lookup, tagged, strict=True)}
    cached, available = {}, True
    try:
        cached = await cache.read(scope, signature, list(unique))
    except (sqlite3.Error, OSError, APIError):
        available = False
    misses = [key for key in unique if key not in cached]
    if misses:
        fitted = await generate([unique[key] for key in misses])
        added = {key: value for key, value in zip(misses, fitted, strict=True) if value}
        cached.update(added)
        if available and added:
            try:
                await cache.write(scope, signature, added)
            except (sqlite3.Error, OSError, APIError):
                available = False
    return lookup, cached, len(unique) - len(misses), available


def similarities(lookup, cached):
    asking = cached.get(lookup[0][1])
    return {identity: sum(a * b for a, b in zip(asking, cached[key], strict=True))
            for identity, key in lookup[1:] if key in cached} if asking else {}


class HybridRanker:
    def __init__(self, settings, sessions, ai):
        self.local = LocalVectors(settings.scientific_directory)
        self.cloud = None
        if settings.values.get("SCIENTIFIC_STORAGE") == "supabase":
            self.cloud = CloudVectors(ScientificRest.from_settings(settings, sessions))
        self.ai = ai

    async def rank(self, data, *, persist_concepts=True):
        scope = (data.workspace, data.project)
        lexical = bm25(data.query, data.studies)
        question = ("query", "query", data.query)
        concept_docs = [(row.id, "document", row.title + "\n" + row.text) for row in data.studies]

        async def concepts(items):
            return [concept_vector(text) for _kind, text in items]

        if persist_concepts:
            tags, local, hits, usable = await vectors(self.local, scope, CONCEPT_SIGNATURE, [question, *concept_docs], concepts)
        else:
            tagged = [question, *concept_docs]
            tags = [(identity, cache_key(kind, value)) for identity, kind, value in tagged]
            local = {key: fitted for (_, key), (_, _, value) in zip(tags, tagged, strict=True)
                     if (fitted := concept_vector(value)) is not None}
            hits, usable = 0, True
        concept_ranks = ranking(similarities(tags, local))
        semantic_ranks = {}
        warnings = []
        receipts = []
        usage = {"external": "off", "semanticStorage": None, "conceptCacheHits": hits, "semanticCacheHits": 0, "warnings": warnings}
        if not usable:
            warnings.append("The local concept cache was unavailable. This run computed vectors in memory.")

        async def embeddings(items):
            request = {"requests": [{"model": "models/" + self.ai.config.embedding, "content": {"parts": [{"text": text}]},
                                      "taskType": ("RETRIEVAL_QUERY" if kind == "query" else "RETRIEVAL_DOCUMENT"),
                                      "outputDimensionality": SIZE} for kind, text in items]}
            response = await self.ai.call("embedding", request)
            raw = json.loads(response.body) if response.status_code == 200 else {}
            if not isinstance(raw, dict):
                raw = {}
            count = sum(len(text.encode()) for _kind, text in items)
            receipts.append(usage_estimate("embedding", self.ai.env, raw, count, response.status_code == 200))
            values = raw.get("embeddings")
            if not isinstance(values, list) or len(values) != len(items):
                raise APIError(502, "The external AI connection could not return a valid embedding batch.", "EMBEDDINGS_UNAVAILABLE")
            fit = [vector(row.get("values")) if isinstance(row, dict) else None for row in values]
            if not all(fit):
                raise APIError(502, "The external AI connection could not return a valid embedding batch.", "EMBEDDINGS_UNAVAILABLE")
            return fit

        eligible = [(row.id, "document", row.publicText) for row in data.studies if row.publicText]
        if data.external and not self.ai.config.can_embed:
            raise APIError(409, "The external embedding settings changed. Authorize a new research run.")
        if data.external:
            if data.embeddingSignature != self.ai.config.embedding_signature:
                raise APIError(409, "The external embedding settings changed. Authorize a new research run.")
            if not eligible:
                usage["external"] = "no-public-metadata"
            else:
                try:
                    cache = self.cloud or self.local
                    tags, semantic, hits, usable = await vectors(cache, scope, data.embeddingSignature, [question, *eligible], embeddings)
                    scores = similarities(tags, semantic)
                    usage["semanticStorage"] = cache.name if usable else "In memory"
                    if usable and self.cloud:
                        try:
                            response = await self.cloud.rank(scope, data.embeddingSignature, [key for _, key in tags[1:]], semantic[tags[0][1]])
                            if all(type(response.get(key)) in {float, int} and math.isfinite(response[key]) for _, key in tags[1:]):
                                scores = {identity: response[key] for identity, key in tags[1:]}
                            else:
                                warnings.append("The SQL rank returned incomplete coverage. This run used its validated in-memory vectors.")
                        except APIError:
                            warnings.append("The SQL rank was unavailable. This run ranked its validated vectors in memory.")
                    elif not usable:
                        warnings.append("The semantic cache was unavailable. This run ranked its newly generated vectors in memory.")
                    semantic_ranks = ranking(scores, -math.inf)
                    usage.update({"external": "used", "semanticCacheHits": hits})
                except APIError as exc:
                    if exc.code != "EMBEDDINGS_UNAVAILABLE":
                        raise
                    usage["external"] = "fallback"
                    warnings.append("Semantic embeddings were unavailable. This run used keyword and local concept ranking.")
        keyword_ranks = ranking(lexical)
        output = {}
        for item in data.studies:
            key = item.id
            base, local, semantic = keyword_ranks.get(key), concept_ranks.get(key), semantic_ranks.get(key)
            fused = sum(weight / (20 + rank) for rank, weight in ((base, 1), (local, 1), (semantic, .5)) if rank)
            output[key] = {"keywordScore": float(f"{lexical[key]:.8g}"), "keywordRank": base, "conceptRank": local,
                           "semanticRank": semantic, "fused": float(f"{fused:.8g}")}
        return {"ranks": output, "usage": usage, "receipts": receipts}


async def rank_api(request, key):
    private_credential(request, key)
    try:
        payload = RankRequest.model_validate(await request_json(request, 1_048_576))
    except ValidationError as exc:
        raise APIError(400, "Invalid private research ranking request.") from exc
    if not HEX_ID.fullmatch(payload.workspace) or not HEX_ID.fullmatch(payload.project) or len({row.id for row in payload.studies}) != len(payload.studies):
        raise APIError(400, "Invalid private research ranking scope.")
    return await while_connected(request, request.app.state.ranks.rank(payload))
