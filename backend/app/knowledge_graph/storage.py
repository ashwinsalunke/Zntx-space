import asyncio
import json
import sqlite3
import time
from collections import OrderedDict
from contextlib import closing

from ..core import APIError, compact_json, utc_now
from .model import MAX_ALIASES, MAX_EDGES, MAX_ENTITIES, MAX_EVIDENCE

PREFIX = "zntx_kg_"
COLLECTIONS = {
    "entities": ("id", "kind", "label", "qualifier", "attributes"),
    "names": ("entity", "namespace", "value", "normalized", "url"),
    "edges": ("id", "subject", "predicate", "object"),
    "evidence": ("id", "edge", "polarity", "category", "method", "status", "context", "source"),
}
CAPS = dict(zip(COLLECTIONS, (MAX_ENTITIES, MAX_ALIASES, MAX_EDGES, MAX_EVIDENCE), strict=True))
JSON_FIELDS = {"meta", "attributes", "context", "source", "data"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS zntx_kg_versions(
  workspace_hash TEXT NOT NULL,id TEXT NOT NULL,project_id TEXT NOT NULL,report_id TEXT NOT NULL,
  created_at TEXT NOT NULL,deleted INTEGER NOT NULL DEFAULT 0,meta TEXT NOT NULL,PRIMARY KEY(workspace_hash,id),
  FOREIGN KEY(workspace_hash,id) REFERENCES zntx_scientific_jobs(workspace_hash,id),
  FOREIGN KEY(workspace_hash,report_id) REFERENCES zntx_scientific_jobs(workspace_hash,id)
);
CREATE INDEX IF NOT EXISTS kg_versions_report ON zntx_kg_versions(workspace_hash,report_id,created_at DESC);
CREATE TABLE IF NOT EXISTS zntx_kg_entities(
  workspace_hash TEXT NOT NULL,version_id TEXT NOT NULL,id TEXT NOT NULL,kind TEXT NOT NULL,label TEXT NOT NULL,
  qualifier TEXT NOT NULL,attributes TEXT NOT NULL,PRIMARY KEY(workspace_hash,version_id,id),
  FOREIGN KEY(workspace_hash,version_id) REFERENCES zntx_kg_versions(workspace_hash,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS zntx_kg_names(
  workspace_hash TEXT NOT NULL,version_id TEXT NOT NULL,entity TEXT NOT NULL,namespace TEXT NOT NULL,
  value TEXT NOT NULL,normalized TEXT NOT NULL,url TEXT NOT NULL,
  PRIMARY KEY(workspace_hash,version_id,entity,namespace,normalized),
  FOREIGN KEY(workspace_hash,version_id,entity) REFERENCES zntx_kg_entities(workspace_hash,version_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS kg_names_lookup ON zntx_kg_names(workspace_hash,version_id,namespace,normalized);
CREATE TABLE IF NOT EXISTS zntx_kg_edges(
  workspace_hash TEXT NOT NULL,version_id TEXT NOT NULL,id TEXT NOT NULL,subject TEXT NOT NULL,predicate TEXT NOT NULL,object TEXT NOT NULL,
  revision INTEGER NOT NULL DEFAULT 0,decision TEXT,PRIMARY KEY(workspace_hash,version_id,id),
  FOREIGN KEY(workspace_hash,version_id,subject) REFERENCES zntx_kg_entities(workspace_hash,version_id,id) ON DELETE CASCADE,
  FOREIGN KEY(workspace_hash,version_id,object) REFERENCES zntx_kg_entities(workspace_hash,version_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS kg_edges_subject ON zntx_kg_edges(workspace_hash,version_id,subject,predicate);
CREATE INDEX IF NOT EXISTS kg_edges_object ON zntx_kg_edges(workspace_hash,version_id,object,predicate);
CREATE TABLE IF NOT EXISTS zntx_kg_evidence(
  workspace_hash TEXT NOT NULL,version_id TEXT NOT NULL,id TEXT NOT NULL,edge TEXT NOT NULL,polarity TEXT NOT NULL,
  category TEXT NOT NULL,method TEXT NOT NULL,status TEXT NOT NULL,context TEXT NOT NULL,source TEXT NOT NULL,
  PRIMARY KEY(workspace_hash,version_id,id),
  FOREIGN KEY(workspace_hash,version_id,edge) REFERENCES zntx_kg_edges(workspace_hash,version_id,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS kg_evidence_edge ON zntx_kg_evidence(workspace_hash,version_id,edge);
CREATE TABLE IF NOT EXISTS zntx_kg_reviews(
  workspace_hash TEXT NOT NULL,version_id TEXT NOT NULL,edge TEXT NOT NULL,revision INTEGER NOT NULL,
  decision TEXT NOT NULL,note TEXT NOT NULL,created_at TEXT NOT NULL,PRIMARY KEY(workspace_hash,version_id,edge,revision),
  FOREIGN KEY(workspace_hash,version_id,edge) REFERENCES zntx_kg_edges(workspace_hash,version_id,id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS zntx_kg_snapshots(
  workspace_hash TEXT NOT NULL,version_id TEXT NOT NULL,id TEXT NOT NULL,label TEXT NOT NULL,
  shared INTEGER NOT NULL DEFAULT 0,created_at TEXT NOT NULL,data TEXT NOT NULL,PRIMARY KEY(workspace_hash,version_id,id),
  FOREIGN KEY(workspace_hash,version_id) REFERENCES zntx_kg_versions(workspace_hash,id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS kg_memory ON zntx_kg_snapshots(workspace_hash,created_at DESC) WHERE shared=1;
"""


def values(row, columns):
    return tuple(compact_json(row[key]).decode() if key in JSON_FIELDS else row[key] for key in columns)


def insert(connection, name, scope, columns, rows):
    marks = ",".join("?" for _ in range(len(scope) + len(columns)))
    fields = ",".join(("workspace_hash", "version_id", *columns))
    connection.executemany(f"INSERT INTO {PREFIX}{name} ({fields}) VALUES ({marks})",
                           ((*scope, *values(row, columns)) for row in rows))


class GraphStore:
    def __init__(self, jobs):
        self.jobs = jobs
        self.rest = jobs.rest
        self.ready = False
        self.initialize_lock = asyncio.Lock()
        self.cache = OrderedDict()

    async def local(self, operation):
        def connect(action):
            with closing(sqlite3.connect(self.jobs.path, timeout=4)) as connection, connection:
                connection.row_factory = sqlite3.Row
                connection.execute("PRAGMA foreign_keys=ON")
                return action(connection)

        if not self.ready:
            async with self.initialize_lock:
                if not self.ready:
                    await self.jobs.sql("SELECT 1")
                    await asyncio.to_thread(connect, lambda connection: connection.executescript(SCHEMA))
                    self.ready = True
        return await asyncio.to_thread(connect, operation)

    async def rows(self, name, where, limit, *, columns="*", order=""):
        if self.rest:
            params = {key: "eq." + (str(value).lower() if type(value) is bool else str(value)) for key, value in where.items()}
            params.update(select=columns, limit=limit)
            if order:
                params["order"] = ",".join(item.strip().replace(" DESC", ".desc") for item in order.split(","))
            return await self.rest.query(PREFIX + name, params=params)

        clause = " AND ".join(key + "=?" for key in where)
        sort = " ORDER BY " + order if order else ""

        def query(connection):
            output = []
            for raw in connection.execute(f"SELECT {columns} FROM {PREFIX}{name} WHERE {clause}{sort} LIMIT ?",
                                          (*where.values(), limit)):
                row = dict(raw)
                for key in JSON_FIELDS & row.keys():
                    row[key] = json.loads(row[key])
                for key in {"shared", "deleted"} & row.keys():
                    row[key] = bool(row[key])
                output.append(row)
            return output

        return await self.local(query)

    async def version(self, owner, version):
        rows = await self.rows("versions", {"workspace_hash": owner, "id": version}, 1)
        return rows[0] if rows else None

    async def versions(self, owner, report):
        return await self.rows("versions", {"workspace_hash": owner, "report_id": report, "deleted": False}, 10,
                               columns="id,created_at,meta", order="created_at DESC,id")

    async def publish(self, job, result):
        owner, version = job["workspace_hash"], job["id"]
        packet = {name: result[name] for name in COLLECTIONS}
        if len(compact_json(packet)) > 1_780_000:
            raise APIError(413, "The graph exceeded its saved evidence limit. Choose fewer source records.")
        meta = result["meta"]
        if self.rest:
            return await self.rest.query("rpc/zntx_kg_publish", "POST", data={
                "p_owner": owner, "p_id": version, "p_revision": job["revision"], "p_meta": meta, "p_packet": packet,
            })

        def save(connection):
            connection.execute("BEGIN IMMEDIATE")
            state = connection.execute("SELECT revision,status,kind FROM zntx_scientific_jobs WHERE workspace_hash=? AND id=?",
                                       (owner, version)).fetchone()
            if not state or tuple(state) != (job["revision"], "running", "knowledge-graph"):
                return False
            now, info = utc_now(), compact_json(meta).decode()
            connection.execute("INSERT INTO zntx_kg_versions (workspace_hash,id,project_id,report_id,created_at,meta) VALUES(?,?,?,?,?,?)",
                               (owner, version, job["project_id"], job["parent_id"], now, info))
            for name, columns in COLLECTIONS.items():
                insert(connection, name, (owner, version), columns, packet[name])
            connection.execute("UPDATE zntx_scientific_jobs SET status='completed',stage='Complete',progress=100,"
                               "lease_until=NULL,result=?,revision=revision+1,updated_at=? WHERE workspace_hash=? AND id=?",
                               (info, now, owner, version))
            return True

        return await self.local(save)

    async def graph(self, owner, version, *, fresh=False):
        key = (owner, version)
        now = time.monotonic()
        if not fresh and key in self.cache and now - self.cache[key][0] < 45:
            self.cache.move_to_end(key)
            return self.cache[key][1]
        scope = {"workspace_hash": owner, "version_id": version}
        fields = {name: ",".join(columns) for name, columns in COLLECTIONS.items()}
        fields["edges"] += ",revision,decision"
        records = await asyncio.gather(*(self.rows(name, scope, cap, columns=fields[name]) for name, cap in CAPS.items()))
        graph = dict(zip(CAPS, records, strict=True))
        self.cache[key] = (now, graph)
        self.cache.move_to_end(key)
        if len(self.cache) > 12:
            self.cache.popitem(last=False)
        return graph

    async def evidence(self, owner, version, edge):
        scope = {"workspace_hash": owner, "version_id": version, "edge": edge}
        return await asyncio.gather(
            self.rows("evidence", scope, MAX_EVIDENCE, columns=",".join(COLLECTIONS["evidence"]), order="id"),
            self.rows("reviews", scope, 12, columns="revision,decision,note,created_at", order="revision DESC"),
        )

    async def review(self, owner, version, edge, revision, decision, note):
        if self.rest:
            saved = await self.rest.query("rpc/zntx_kg_review", "POST", data={
                "p_owner": owner, "p_version": version, "p_edge": edge, "p_revision": revision,
                "p_decision": decision, "p_note": note,
            })
        else:
            def update(connection):
                changed = connection.execute("UPDATE zntx_kg_edges SET revision=revision+1, decision=? "
                                             "WHERE workspace_hash=? AND version_id=? AND id=? AND revision=? AND revision<12",
                                             (decision, owner, version, edge, revision)).rowcount
                if not changed:
                    return False
                connection.execute("INSERT INTO zntx_kg_reviews VALUES(?,?,?,?,?,?,?)",
                                   (owner, version, edge, revision + 1, decision, note, utc_now()))
                return True
            saved = await self.local(update)
        self.cache.pop((owner, version), None)
        return saved

    async def snapshots(self, owner, version, *, identity=None):
        scope = {"workspace_hash": owner, "version_id": version}
        if identity:
            return await self.rows("snapshots", {**scope, "id": identity}, 1)
        return await self.rows("snapshots", scope, 12, columns="id,label,created_at,shared", order="created_at DESC,id")

    async def save_snapshot(self, owner, version, entry):
        if self.rest:
            saved = await self.rest.query("rpc/zntx_kg_snapshot", "POST",
                                          data={"p_owner": owner, "p_version": version, "p_entry": entry})
        else:
            def save(connection):
                connection.execute("BEGIN IMMEDIATE")
                if not connection.execute("SELECT 1 FROM zntx_kg_versions WHERE workspace_hash=? AND id=? AND deleted=0",
                                          (owner, version)).fetchone():
                    return False
                if connection.execute("SELECT count(*) FROM zntx_kg_snapshots WHERE workspace_hash=? AND version_id=?",
                                      (owner, version)).fetchone()[0] >= 12:
                    return False
                insert(connection, "snapshots", (owner, version), tuple(entry), [entry])
                return True
            saved = await self.local(save)
        if not saved:
            raise APIError(409, "This version was removed or already contains 12 snapshots.")

    async def shared(self, owner):
        return await self.rows("snapshots", {"workspace_hash": owner, "shared": True}, 12, order="created_at DESC,id")

    async def delete_snapshot(self, owner, version, identity):
        if self.rest:
            return bool(await self.rest.query(PREFIX + "snapshots", "DELETE", params={
                "workspace_hash": "eq." + owner, "version_id": "eq." + version, "id": "eq." + identity,
            }))
        return bool(await self.local(lambda conn: conn.execute("DELETE FROM zntx_kg_snapshots WHERE "
                    "workspace_hash=? AND version_id=? AND id=?", (owner, version, identity)).rowcount))

    async def remove(self, owner, version):
        if self.rest:
            saved = await self.rest.query("rpc/zntx_kg_remove", "POST", data={"p_owner": owner, "p_id": version})
        else:
            def remove(connection):
                connection.execute("BEGIN IMMEDIATE")
                changed = connection.execute("UPDATE zntx_kg_versions SET deleted=1,meta='{}' WHERE workspace_hash=? "
                                             "AND id=? AND deleted=0", (owner, version)).rowcount
                for table in ("entities", "snapshots"):
                    connection.execute(f"DELETE FROM {PREFIX}{table} WHERE workspace_hash=? AND version_id=?", (owner, version))
                return bool(changed)
            saved = await self.local(remove)
        self.cache.pop((owner, version), None)
        return saved
