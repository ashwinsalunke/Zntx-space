import asyncio
import json
import re
import sqlite3
from contextlib import closing

import httpx

from .config import LOOPBACK, origin
from .core import APIError, compact_json, utc_now

SECRET = re.compile(r"sb_secret_[A-Za-z0-9_-]{16,}\Z")
JOBS = "zntx_scientific_jobs"
RESEARCH_JOBS = "zntx_research_sessions"
GRAPH_ROUTES = {
    *("zntx_kg_" + record for record in ("versions", "entities", "names", "edges", "evidence", "reviews", "snapshots")),
    "rpc/zntx_kg_publish", "rpc/zntx_kg_review", "rpc/zntx_kg_remove", "rpc/zntx_kg_snapshot",
}
LAB_ROUTES = {
    "zntx_lab_members", "zntx_lab_records", "zntx_lab_revisions", "rpc/zntx_lab_member_change", "rpc/zntx_lab_commit", "rpc/zntx_lab_heads",
}
MAX_JOBS = 300
MAX_WORKSPACE_JOBS = 70
SUMMARY = "id,project_id,kind,title,status,stage,progress,attempt,created_at,updated_at,error"
MUTABLE = {"title", "status", "stage", "progress", "attempt", "lease_until", "result", "error", "usage_log"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS zntx_scientific_jobs (
  workspace_hash TEXT NOT NULL, id TEXT NOT NULL, project_id TEXT NOT NULL, kind TEXT NOT NULL, title TEXT NOT NULL,
  status TEXT NOT NULL, stage TEXT NOT NULL, progress INTEGER NOT NULL, attempt INTEGER NOT NULL, revision INTEGER NOT NULL,
  input_bytes INTEGER NOT NULL, input TEXT NOT NULL, result TEXT, error TEXT, lease_until TEXT, parent_id TEXT,
  usage_log TEXT NOT NULL DEFAULT '[]', created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  PRIMARY KEY(workspace_hash,id), CHECK ((status='running')=(lease_until IS NOT NULL)),
  CHECK ((status='completed')=(result IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS scientific_project ON zntx_scientific_jobs(workspace_hash,project_id,updated_at DESC);
CREATE INDEX IF NOT EXISTS scientific_queue ON zntx_scientific_jobs(created_at) WHERE status='queued';
CREATE INDEX IF NOT EXISTS scientific_lease ON zntx_scientific_jobs(lease_until) WHERE status='running';
"""


class ScientificRest:
    """The server-only PostgREST interface used by scientific jobs and pgvector."""

    def __init__(self, value, key, client):
        self.base = origin(value, private_hosts=LOOPBACK | {"kong"}, public_https=True)
        if not self.base or not SECRET.fullmatch(key):
            raise ValueError("Configure the scientific Supabase URL and server-only secret key.")
        self.key = key
        self.client = client

    @classmethod
    def from_settings(cls, settings, client):
        return cls(settings.values.get("SUPABASE_URL", ""), settings.values.get("SCIENTIFIC_SUPABASE_SECRET_KEY", ""), client)

    async def query(self, route, method="GET", params=None, data=None, prefer="return=representation"):
        if route not in GRAPH_ROUTES and route not in LAB_ROUTES and route not in {JOBS, RESEARCH_JOBS, "zntx_scientific_embeddings", "zntx_statistics_artifacts",
                         "rpc/zntx_save_scientific_embeddings", "rpc/zntx_rank_scientific_embeddings"}:
            raise ValueError("Unknown scientific storage route.")
        try:
            async with asyncio.timeout(8):
                response = await self.client.request(method, self.base + "/rest/v1/" + route, params=params, json=data,
                                                     headers={"apikey": self.key, "Prefer": prefer},
                                                     follow_redirects=False)
                if response.is_success:
                    return response.json()
        except (TimeoutError, httpx.RequestError, ValueError) as exc:
            raise APIError(503, "Scientific job storage could not be reached. Retry shortly.") from exc
        if response.status_code == 404:
            raise APIError(503, "Apply the scientific migrations before using Supabase scientific storage.")
        raise APIError(503, "Scientific storage rejected the operation. Check the private storage settings.")


class ScientificJobs:
    """The existing SQLite and PostgREST row protocol, shared with Express rollback."""

    def __init__(self, settings, client, *, research=False):
        self.research = research
        self.table = RESEARCH_JOBS if research else JOBS
        self.path = settings.scientific_directory / ("research.sqlite" if research else "jobs.sqlite")
        self.mode = settings.values.get("SCIENTIFIC_STORAGE") or "sqlite"
        if self.mode not in {"sqlite", "supabase"}:
            raise ValueError("SCIENTIFIC_STORAGE must be sqlite or supabase.")
        self.rest = ScientificRest.from_settings(settings, client) if self.mode == "supabase" else None
        self.initialized = False
        self.init_lock = asyncio.Lock()

    def initialize(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=3)) as connection, connection:
            if self.research:
                self.path.chmod(0o600)
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(SCHEMA.replace(JOBS, self.table))
            connection.execute("BEGIN IMMEDIATE")
            columns = {row[1] for row in connection.execute(f"PRAGMA table_info({self.table})")}
            if self.research:
                if "checkpoint" not in columns:
                    connection.execute(f"ALTER TABLE {self.table} ADD COLUMN checkpoint TEXT")
                if "scope_actor" not in columns:
                    connection.execute(f"ALTER TABLE {self.table} ADD COLUMN scope_actor TEXT NOT NULL DEFAULT ''")
                connection.execute(f"CREATE INDEX IF NOT EXISTS research_scope ON {self.table}"
                                   "(workspace_hash,project_id,scope_actor,updated_at DESC)")
                connection.execute(f"CREATE INDEX IF NOT EXISTS research_expiry ON {self.table}"
                                   "(updated_at) WHERE status IN ('completed','cancelled','failed')")
                return
            if "parent_id" not in columns:
                connection.execute("ALTER TABLE zntx_scientific_jobs ADD COLUMN parent_id TEXT")
            if "usage_log" not in columns:
                connection.execute("ALTER TABLE zntx_scientific_jobs ADD COLUMN usage_log TEXT NOT NULL DEFAULT '[]'")
            connection.execute("CREATE INDEX IF NOT EXISTS scientific_parent ON zntx_scientific_jobs"
                               "(workspace_hash,parent_id,project_id,created_at DESC) WHERE parent_id IS NOT NULL")

    @staticmethod
    def restore(row):
        result = dict(row)
        for field in ("input", "result", "usage_log", "checkpoint"):
            if isinstance(result.get(field), str):
                result[field] = json.loads(result[field])
        return result

    async def sql(self, query, args=()):
        if not self.initialized:
            async with self.init_lock:
                if not self.initialized:
                    await asyncio.to_thread(self.initialize)
                    self.initialized = True

        def run():
            with closing(sqlite3.connect(self.path, timeout=3)) as connection, connection:
                connection.row_factory = sqlite3.Row
                return [self.restore(row) for row in connection.execute(query, args).fetchall()]

        return await asyncio.to_thread(run)

    async def scan(self, *, expired=False, kind=None):
        timestamp = utc_now()
        status = "running" if expired else "queued"
        order = "lease_until" if expired else "created_at,id"
        filters = {"status": "eq." + status, "attempt": "lt.3", "order": order, "limit": 12}
        if expired:
            filters.pop("attempt")
            filters["lease_until"] = "lte." + timestamp
        if kind:
            filters["kind"] = "eq." + kind
        if self.rest:
            return await self.rest.query(self.table, params=filters)
        predicate = " AND lease_until<=?" if expired else " AND attempt<3"
        scoped = " AND kind=?" if kind else ""
        args = (status,) + ((timestamp,) if expired else ()) + ((kind,) if kind else ())
        return await self.sql(f"SELECT * FROM {self.table} WHERE status=?{predicate}{scoped} ORDER BY {order} LIMIT 12", args)

    async def get(self, owner, job_id, *, progress_only=False):
        columns = "status,attempt" if progress_only else "*"
        if self.rest:
            rows = await self.rest.query(self.table, params={"workspace_hash": "eq." + owner, "id": "eq." + job_id,
                                                       "select": columns, "limit": 1})
        else:
            rows = await self.sql(f"SELECT {columns} FROM {self.table} WHERE workspace_hash=? AND id=?", (owner, job_id))
        return rows[0] if rows else None

    async def list(self, owner, project):
        if self.rest:
            return await self.rest.query(self.table, params={"workspace_hash": "eq." + owner, "project_id": "eq." + project,
                                                        "select": SUMMARY, "order": "updated_at.desc", "limit": MAX_WORKSPACE_JOBS})
        return await self.sql(f"SELECT {SUMMARY} FROM {self.table} WHERE workspace_hash=? AND project_id=? "
                              "ORDER BY updated_at DESC LIMIT ?", (owner, project, MAX_WORKSPACE_JOBS))

    async def usage(self):
        columns = "workspace_hash,status,input_bytes"
        if self.rest:
            return await self.rest.query(self.table, params={"select": columns, "limit": MAX_JOBS + 1})
        return await self.sql(f"SELECT {columns} FROM {self.table} LIMIT ?", (MAX_JOBS + 1,))

    async def children(self, owner, parent, kind, *, completed=False, limit=12):
        if self.rest:
            params = {"workspace_hash": "eq." + owner, "parent_id": "eq." + parent, "kind": "eq." + kind,
                      "select": SUMMARY, "order": "created_at.desc,id", "limit": limit}
            if completed:
                params["status"] = "eq.completed"
            return await self.rest.query(self.table, params=params)
        status = " AND status='completed'" if completed else ""
        return await self.sql(f"SELECT {SUMMARY} FROM {self.table} WHERE workspace_hash=? AND parent_id=? AND kind=?{status} "
                              "ORDER BY created_at DESC,id LIMIT ?", (owner, parent, kind, limit))

    async def create(self, row):
        now = utc_now()
        values = {key: row[key] for key in ("workspace_hash", "id", "project_id", "kind", "title", "input", "input_bytes")}
        values.update(parent_id=row.get("parent_id"), status="queued", stage="Waiting to start", progress=0, attempt=0,
                      revision=0, lease_until=None, result=None, error=None, created_at=now, updated_at=now)
        if self.research:
            values["scope_actor"] = row["scope_actor"]
        if self.rest:
            rows = await self.rest.query(self.table, "POST", {"on_conflict": "workspace_hash,id"}, values,
                                         "resolution=ignore-duplicates,return=representation")
        else:
            values["input"] = compact_json(values["input"]).decode()
            columns = ",".join(values)
            placeholders = ",".join("?" for _ in values)
            rows = await self.sql(f"INSERT INTO {self.table} ({columns}) VALUES ({placeholders}) "
                                  "ON CONFLICT (workspace_hash,id) DO NOTHING RETURNING *", tuple(values.values()))
        return rows[0] if rows else None

    async def patch(self, previous, delta):
        allowed = MUTABLE | {"checkpoint"} if self.research else MUTABLE
        if set(delta) - allowed:
            raise ValueError("Invalid scientific job update.")
        update = {**delta, "revision": previous["revision"] + 1, "updated_at": utc_now()}
        owner, job_id, revision = (previous[key] for key in ("workspace_hash", "id", "revision"))
        if self.rest:
            rows = await self.rest.query(self.table, "PATCH", {"workspace_hash": "eq." + owner, "id": "eq." + job_id,
                                                        "revision": "eq." + str(revision)}, update)
        else:
            columns = ",".join(key + "=?" for key in update)
            values = [compact_json(value).decode() if key in {"result", "usage_log", "checkpoint"} and value is not None else value
                      for key, value in update.items()]
            rows = await self.sql(f"UPDATE {self.table} SET {columns} WHERE workspace_hash=? AND id=? AND revision=? RETURNING *",
                                  (*values, owner, job_id, revision))
        return rows[0] if rows else None
