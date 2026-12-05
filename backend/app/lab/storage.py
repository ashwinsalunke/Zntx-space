import asyncio
import json
import sqlite3
from contextlib import closing

from ..core import APIError, compact_json, sha256

MEMBERS = "zntx_lab_members"
RECORDS = "zntx_lab_records"
REVISIONS = "zntx_lab_revisions"
MEMBER_FIELDS = "id,label,role,created_at,revoked_at"
RECORD_FIELDS = "id,project_id,kind,author_id,title,status,revision,created_at,updated_at"
REVISION_FIELDS = "record_id,revision,created_at,actor_id,action,title,status,digest,previous_digest"
SCHEMA = """
create table if not exists zntx_lab_members (
  workspace_hash text not null, id text not null, secret_hash text not null, label text not null,
  role text not null check (role in ('owner','researcher','reviewer')), created_at text not null, revoked_at text,
  primary key (workspace_hash,id), unique (workspace_hash,secret_hash)
);
create unique index if not exists lab_one_owner on zntx_lab_members(workspace_hash) where role='owner';
create table if not exists zntx_lab_records (
  workspace_hash text not null, project_id text not null, id text not null, kind text not null, author_id text not null,
  title text not null, status text not null, revision integer not null check (revision between 1 and 80),
  history_bytes integer not null check (history_bytes>0), created_at text not null, updated_at text not null,
  primary key (workspace_hash,project_id,id),
  foreign key (workspace_hash,author_id) references zntx_lab_members(workspace_hash,id)
);
create index if not exists lab_record_order on zntx_lab_records(workspace_hash,project_id,updated_at desc,id);
create table if not exists zntx_lab_revisions (
  workspace_hash text not null, project_id text not null, record_id text not null, revision integer not null,
  created_at text not null, actor_id text not null, action text not null, title text not null, status text not null,
  digest text not null, previous_digest text, entry text not null,
  primary key(workspace_hash,project_id,record_id,revision),
  foreign key(workspace_hash,project_id,record_id) references zntx_lab_records(workspace_hash,project_id,id),
  foreign key(workspace_hash,actor_id) references zntx_lab_members(workspace_hash,id)
);
create index if not exists lab_timeline
  on zntx_lab_revisions(workspace_hash,project_id,created_at desc,record_id,revision);
"""


def serialize_entry(entry):
    return json.dumps(entry, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode()


def checked_version(row):
    if sha256(serialize_entry(row["entry"])) != row["digest"]:
        raise APIError(503, "The saved revision failed its integrity check.")
    return row


def result_error(result):
    errors = {
        "conflict": (409, "This record has a newer revision. Reopen it before saving."),
        "forbidden": (403, "Your laboratory role does not allow this action."),
        "initialized": (409, "A laboratory owner already exists. Use an issued access key."),
        "limit": (429, "The laboratory has reached its saved record, revision, or member limit."),
        "missing": (404, "This active laboratory member was not found."),
    }
    if result != "ok":
        raise APIError(*errors.get(result, (503, "Laboratory storage could not complete the operation.")))


class LabStore:
    def __init__(self, directory, rest):
        self.path = directory / "laboratory.sqlite"
        self.rest = rest
        self.ready = False
        self.init_lock = asyncio.Lock()
        self.slots = asyncio.Semaphore(8)

    def initialize(self):
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            self.path.chmod(0o600)
            db.execute("pragma journal_mode=wal")
            db.executescript(SCHEMA)

    async def local(self, operation, *, write=False):
        if not self.ready:
            async with self.init_lock:
                if not self.ready:
                    await asyncio.to_thread(self.initialize)
                    self.ready = True

        def execute():
            with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
                db.row_factory = sqlite3.Row
                db.execute("pragma foreign_keys=on")
                if write:
                    db.execute("begin immediate")
                return operation(db)

        async with self.slots:
            return await asyncio.to_thread(execute)

    async def query(self, table, where, columns, limit, order=()):
        # Table names, column names and ordering are owned by this module.
        if self.rest:
            params = {key: "eq." + str(value) for key, value in where.items()}
            params.update(select=columns, limit=limit)
            if order:
                params["order"] = ",".join(order)
            return await self.rest.query(table, params=params)
        ordering = " order by " + ",".join(value.replace(".", " ") for value in order) if order else ""
        condition = " and ".join(key + "=?" for key in where)

        def read(db):
            rows = [dict(row) for row in db.execute(f"select {columns} from {table} where {condition}{ordering} limit ?",
                                                    (*where.values(), limit))]
            for row in rows:
                if "entry" in row:
                    row["entry"] = json.loads(row["entry"])
            return rows

        return await self.local(read)

    async def members(self, owner):
        return await self.query(MEMBERS, {"workspace_hash": owner}, MEMBER_FIELDS, 64, ("created_at.asc", "id"))

    async def actor(self, owner, secret_hash):
        rows = await self.query(MEMBERS, {"workspace_hash": owner, "secret_hash": secret_hash}, MEMBER_FIELDS, 1)
        return rows[0] if rows and not rows[0]["revoked_at"] else None

    async def active_actor(self, owner, identity):
        rows = await self.query(MEMBERS, {"workspace_hash": owner, "id": identity}, "id,revoked_at", 1)
        return bool(rows and not rows[0]["revoked_at"])

    async def initialized(self, owner):
        return bool(await self.query(MEMBERS, {"workspace_hash": owner, "role": "owner"}, "id", 1))

    async def member_change(self, owner, actor, action, member):
        def change(db):
            if action == "bootstrap":
                if db.execute("select 1 from zntx_lab_members where workspace_hash=? and role='owner'", (owner,)).fetchone():
                    return "initialized"
            elif not db.execute("select 1 from zntx_lab_members where workspace_hash=? and id=? and role='owner' and revoked_at is null",
                                (owner, actor)).fetchone():
                return "forbidden"
            if action == "revoke":
                cursor = db.execute("update zntx_lab_members set revoked_at=? where workspace_hash=? and id=? "
                                    "and role<>'owner' and revoked_at is null", (member["at"], owner, member["id"]))
                return "ok" if cursor.rowcount else "missing"
            if db.execute("select count(*) from zntx_lab_members where workspace_hash=?", (owner,)).fetchone()[0] >= 64:
                return "limit"
            db.execute("insert into zntx_lab_members values (?,?,?,?,?,?,null)",
                       (owner, member["id"], member["secret_hash"], member["label"], member["role"], member["at"]))
            return "ok"

        result = (await self.rest.query("rpc/zntx_lab_member_change", "POST", data={
            "p_workspace": owner, "p_actor": actor, "p_action": action, "p_member": member,
        }) if self.rest else await self.local(change, write=True))
        result_error(result)

    async def records(self, owner, project):
        return await self.query(RECORDS, {"workspace_hash": owner, "project_id": project}, RECORD_FIELDS, 64, ("updated_at.desc", "id"))

    async def head(self, owner, project, record):
        rows = await self.query(RECORDS, {"workspace_hash": owner, "project_id": project, "id": record}, RECORD_FIELDS, 1)
        return rows[0] if rows else None

    async def revisions(self, owner, project, record=None):
        where = {"workspace_hash": owner, "project_id": project}
        if record is not None:
            return await self.query(REVISIONS, {**where, "record_id": record}, REVISION_FIELDS, 80, ("revision.desc",))
        return await self.query(REVISIONS, where, REVISION_FIELDS, 48, ("created_at.desc", "record_id", "revision.desc"))

    async def version(self, owner, project, record, revision):
        where = {"workspace_hash": owner, "project_id": project, "record_id": record, "revision": revision}
        rows = await self.query(REVISIONS, where, REVISION_FIELDS + ",entry", 1)
        return checked_version(rows[0]) if rows else None

    async def current_versions(self, owner, project):
        if self.rest:
            rows = await self.rest.query("rpc/zntx_lab_heads", params={"p_workspace": owner, "p_project": project})
        else:
            def read(db):
                rows = db.execute("select v.record_id, v.revision, v.title, v.status, v.digest, v.entry, r.kind "
                                  "from zntx_lab_records r join zntx_lab_revisions v on "
                                  "(v.workspace_hash,v.project_id,v.record_id,v.revision)=(r.workspace_hash,r.project_id,r.id,r.revision) "
                                  "where r.workspace_hash=? and r.project_id=? order by r.updated_at desc,r.id limit 64", (owner, project))
                return [{**row, "entry": json.loads(row["entry"])} for row in rows]

            rows = await self.local(read)
        return [checked_version(row) for row in rows]

    async def commit(self, owner, project, record, kind, expected, previous, entry):
        encoded = serialize_entry(entry)
        size = len(encoded)
        if size > 96000:
            raise APIError(413, "This revision exceeds 96 KB. Link records and files for additional detail.")
        digest = sha256(encoded)
        at = entry["recordedAt"]
        actor = entry["actor"]["id"]
        scope = (owner, project, record)

        def write(db):
            if not db.execute("select 1 from zntx_lab_members where workspace_hash=? and id=? and revoked_at is null",
                              (owner, actor)).fetchone():
                return "forbidden"
            head = db.execute("select revision from zntx_lab_records where workspace_hash=? and project_id=? and id=?", scope).fetchone()
            if (head[0] if head else 0) != expected:
                return "conflict"
            if expected and not db.execute("select 1 from zntx_lab_revisions where workspace_hash=? and project_id=? "
                                           "and record_id=? and revision=? and digest=?", (*scope, expected, previous)).fetchone():
                return "conflict"
            totals = db.execute("select count(*), coalesce(sum(history_bytes),0) from zntx_lab_records where workspace_hash=?",
                                (owner,)).fetchone()
            project_totals = db.execute("select count(*), coalesce(sum(history_bytes),0) from zntx_lab_records "
                                        "where workspace_hash=? and project_id=?", (owner, project)).fetchone()
            if expected >= 80 or totals[1] + size > 24000000 or project_totals[1] + size > 8000000:
                return "limit"
            if expected == 0:
                if totals[0] >= 160 or project_totals[0] >= 64:
                    return "limit"
                db.execute("insert into zntx_lab_records values (?,?,?,?,?,?,?,1,?,?,?)",
                           (*scope, kind, actor, entry["title"], entry["status"], size, at, at))
            else:
                db.execute("update zntx_lab_records set title=?, status=?, revision=?, history_bytes=history_bytes+?, updated_at=? "
                           "where workspace_hash=? and project_id=? and id=?",
                           (entry["title"], entry["status"], expected + 1, size, at, *scope))
            db.execute("insert into zntx_lab_revisions values (?,?,?,?,?,?,?,?,?,?,?,?)",
                       (*scope, expected + 1, at, actor, entry["action"], entry["title"], entry["status"], digest, previous,
                        encoded.decode()))
            return "ok"

        result = (await self.rest.query("rpc/zntx_lab_commit", "POST", data={
            "p_workspace": owner, "p_project": project, "p_id": record, "p_kind": kind, "p_expected": expected,
            "p_digest": digest, "p_previous": previous, "p_bytes": size, "p_entry": entry,
        }) if self.rest else await self.local(write, write=True))
        result_error(result)
        return {"record_id": record, "revision": expected + 1, "created_at": at, "actor_id": actor,
                "action": entry["action"], "title": entry["title"], "status": entry["status"], "digest": digest,
                "previous_digest": previous, "entry": entry}
