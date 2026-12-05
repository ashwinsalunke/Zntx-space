import asyncio
import json
import sqlite3
from contextlib import closing

from .core import APIError, compact_json, utc_now

TABLE = "zntx_statistics_artifacts"
SUMMARY = "id,kind,created_at,archived,meta"
LIMITS = {"dataset": (10, 36, 200), "analysis": (24, 96, 600)}
SCHEMA = """
CREATE TABLE IF NOT EXISTS zntx_statistics_artifacts (
    workspace_hash TEXT NOT NULL, report_id TEXT NOT NULL, kind TEXT NOT NULL,
    id TEXT NOT NULL, created_at TEXT NOT NULL, archived INTEGER NOT NULL DEFAULT 0,
    meta TEXT NOT NULL, payload TEXT NOT NULL, PRIMARY KEY(workspace_hash,report_id,kind,id)
);
CREATE INDEX IF NOT EXISTS statistics_kind ON zntx_statistics_artifacts(kind,workspace_hash);
CREATE INDEX IF NOT EXISTS statistics_order ON zntx_statistics_artifacts(workspace_hash,report_id,kind,created_at DESC,id);
"""


class StatisticsStore:
    def __init__(self, directory, rest):
        self.path = directory / "statistics.sqlite"
        self.rest = rest
        self.ready = False
        self.init_lock = asyncio.Lock()
        self.admission = asyncio.Lock()

    def initialize(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
            self.path.chmod(0o600)
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    async def local(self, query, args=()):
        if not self.ready:
            async with self.init_lock:
                if not self.ready:
                    await asyncio.to_thread(self.initialize)
                    self.ready = True

        def execute():
            with closing(sqlite3.connect(self.path, timeout=3)) as db, db:
                db.row_factory = sqlite3.Row
                rows = [dict(row) for row in db.execute(query, args).fetchall()]
                for row in rows:
                    for key in ("meta", "payload"):
                        if key in row:
                            row[key] = json.loads(row[key])
                    if "archived" in row:
                        row["archived"] = bool(row["archived"])
                return rows

        return await asyncio.to_thread(execute)

    @staticmethod
    def scope(owner, report, kind):
        return {"workspace_hash": "eq." + owner, "report_id": "eq." + report, "kind": "eq." + kind}

    async def list(self, owner, report, kind):
        limit = LIMITS[kind][0]
        if self.rest:
            return await self.rest.query(TABLE, params={**self.scope(owner, report, kind), "select": SUMMARY,
                                                        "order": "created_at.desc,id.asc", "limit": limit})
        return await self.local(f"SELECT {SUMMARY} FROM {TABLE} WHERE workspace_hash=? AND report_id=? AND kind=? "
                                "ORDER BY created_at DESC,id LIMIT ?", (owner, report, kind, limit))

    async def get(self, owner, report, kind, identity):
        if self.rest:
            rows = await self.rest.query(TABLE, params={**self.scope(owner, report, kind), "id": "eq." + identity, "limit": 1})
        else:
            rows = await self.local(f"SELECT * FROM {TABLE} WHERE workspace_hash=? AND report_id=? AND kind=? AND id=?",
                                    (owner, report, kind, identity))
        return rows[0] if rows else None

    async def archive(self, owner, report, identity, archived):
        if self.rest:
            rows = await self.rest.query(TABLE, "PATCH", {**self.scope(owner, report, "dataset"), "id": "eq." + identity},
                                         {"archived": archived})
        else:
            rows = await self.local(f"UPDATE {TABLE} SET archived=? WHERE workspace_hash=? AND report_id=? "
                                    f"AND kind='dataset' AND id=? RETURNING {SUMMARY}", (archived, owner, report, identity))
        return rows[0] if rows else None

    async def save_interpretation(self, owner, report, entry, interpretation):
        payload = {**entry["payload"], "interpretation": interpretation}
        if self.rest:
            rows = await self.rest.query(TABLE, "PATCH", {**self.scope(owner, report, "analysis"), "id": "eq." + entry["id"]},
                                         {"payload": payload})
        else:
            rows = await self.local(f"UPDATE {TABLE} SET payload=? WHERE workspace_hash=? AND report_id=? "
                                    "AND kind='analysis' AND id=? RETURNING id",
                                    (compact_json(payload).decode(), owner, report, entry["id"]))
        if not rows:
            raise APIError(503, "The interpretation could not be saved.")

    async def check_quota(self, owner, report, kind):
        report_max, workspace_max, global_max = LIMITS[kind]
        if self.rest:
            rows = await self.rest.query(TABLE, params={"kind": "eq." + kind, "select": "workspace_hash,report_id",
                                                        "limit": global_max})
        else:
            rows = await self.local(f"SELECT workspace_hash,report_id FROM {TABLE} WHERE kind=? LIMIT ?", (kind, global_max))
        scoped = [row for row in rows if row["workspace_hash"] == owner]
        if (len(rows) >= global_max or len(scoped) >= workspace_max
                or sum(row["report_id"] == report for row in scoped) >= report_max):
            raise APIError(429, "This statistics collection has reached its saved record limit.")

    async def create(self, owner, report, kind, identity, meta, payload):
        key = (owner, report, kind, identity)
        async with self.admission:
            if existing := await self.get(*key):
                return existing, True
            await self.check_quota(owner, report, kind)
            meta_json, payload_json = compact_json(meta), compact_json(payload)
            if len(meta_json) > 16_000 or len(payload_json) > 1_900_000:
                raise APIError(413, "The saved statistics record is too large. Use a smaller dataset.")
            values = dict(zip(("workspace_hash", "report_id", "kind", "id"), key, strict=True))
            values.update(created_at=utc_now(), meta=meta, payload=payload)
            if self.rest:
                rows = await self.rest.query(TABLE, "POST", {"on_conflict": "workspace_hash,report_id,kind,id"},
                                             values, "resolution=ignore-duplicates,return=representation")
            else:
                rows = await self.local(f"INSERT INTO {TABLE} (workspace_hash,report_id,kind,id,created_at,meta,payload) "
                                        "VALUES(?,?,?,?,?,?,?) ON CONFLICT DO NOTHING RETURNING *",
                                        (*key, values["created_at"], meta_json.decode(), payload_json.decode()))
            if rows:
                return rows[0], False
            if existing := await self.get(*key):
                return existing, True
            raise APIError(503, "The statistics record could not be saved. Try again.")
