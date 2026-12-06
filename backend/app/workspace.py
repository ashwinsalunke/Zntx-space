import asyncio
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager, closing
from urllib.parse import unquote

import httpx
from fastapi import Request
from starlette.responses import JSONResponse

from .core import APIError, compact_json, js_length, request_json, sha256, utc_now, workspace_token

COLLECTIONS = frozenset({"papers", "searches", "drafts", "projects", "chats", "notes", "reviews", "agents"})
RECORD_COLUMNS = "id,data,created_at,updated_at"
SQL_SCHEMA = """
CREATE TABLE IF NOT EXISTS workspace_records(
  workspace_hash TEXT NOT NULL, collection TEXT NOT NULL, id TEXT NOT NULL,
  data TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  PRIMARY KEY(workspace_hash,collection,id)
);
CREATE INDEX IF NOT EXISTS workspace_records_recent
  ON workspace_records(workspace_hash,collection,updated_at DESC);
"""


def relation(value):
    # Objects and arrays are truthy in the browser, even when empty.
    return isinstance(value, (dict, list)) or bool(value)


def is_project(record):
    return isinstance(record, dict) and (record.get("type") == "research-project"
        or not relation(record.get("type")) and relation(record.get("papers")) and not relation(record.get("workflow")))


def check(collection, record_id=None, data=None, *, writing=False):
    if collection not in COLLECTIONS:
        raise APIError(400, "Unknown workspace collection.")
    if record_id is not None and (not isinstance(record_id, str) or not record_id or js_length(record_id) > 512):
        raise APIError(400, "Invalid record ID.")
    if writing and (not isinstance(data, dict) or len(compact_json(data)) > 1_048_576):
        raise APIError(400, "Record must be a JSON object smaller than 1 MB.")


def unpack(row):
    data = row["data"]
    if isinstance(data, str):
        data = json.loads(data)
    return {**data, "id": row["id"], "createdAt": data.get("createdAt") or row["created_at"], "updatedAt": row["updated_at"]}


def linked_data(before, data, project, *, attach):
    current = before or {}
    ids = list(dict.fromkeys(value for value in (current.get("projectIds") or []) if isinstance(value, str)))
    if project and project not in ids:
        ids.append(project)
    if attach and before is None:
        raise APIError(404, "This saved item is no longer available.")
    return {**(current if attach else data), "projectIds": ids}


def cloud_error(status, code=""):
    if status in {401, 403}:
        return APIError(403, "Cloud storage access was rejected. Check the project connection and workspace permissions.", "CLOUD_ACCESS_DENIED", retryable=False)
    if status == 404 or code == "PGRST205":
        return APIError(503, "The cloud workspace table is unavailable. Check the project storage setup.", "CLOUD_TABLE_UNAVAILABLE", retryable=False)
    if code == "23514":
        return APIError(400, "Cloud storage rejected this record because it exceeds a storage limit or does not match the required format. Keep this page open and export your research before editing it.", "CLOUD_RECORD_REJECTED", retryable=False)
    if code in {"22P05", "22021"}:
        return APIError(400, "The source text contains a character cloud storage cannot accept. Keep this page open and export your research.", "CLOUD_TEXT_REJECTED", retryable=False)
    if status == 429 or status >= 500:
        return APIError(503, "Cloud storage is temporarily unavailable or still starting. Your work has not synced yet. Keep this page open and retry shortly.", "CLOUD_TEMPORARILY_UNAVAILABLE", retryable=True)
    return APIError(400, "Cloud storage could not accept this request. Your changes have not been saved. Keep this page open and retry.", "CLOUD_REQUEST_REJECTED", retryable=False)


class PostgrestWorkspace:
    def __init__(self, url, key, client, *, server_only=False):
        self.url = url + "/rest/v1/zntx_records"
        self.key = key
        self.client = client
        self.server_only = server_only

    async def query(self, token, method, filters, data=None):
        headers = {"apikey": self.key, "X-Workspace-Token": token,
                   "Prefer": "resolution=merge-duplicates,return=representation", "Content-Type": "application/json"}
        if self.server_only:
            owner = sha256(token)
            headers.pop("X-Workspace-Token")
            if not self.key.startswith("sb_secret_"):
                headers["Authorization"] = "Bearer " + self.key
            if method == "POST":
                data = {**data, "workspace_hash": owner}
            else:
                filters = {**filters, "workspace_hash": "eq." + owner}
        try:
            async with asyncio.timeout(18):
                for attempt in range(3):
                    try:
                        response = await self.client.request(method, self.url, params=filters, headers=headers, json=data)
                        if response.status_code < 500 or attempt == 2:
                            break
                    except httpx.RequestError:
                        if attempt == 2:
                            raise
                    await asyncio.sleep(.35 * (attempt + 1))
        except (httpx.RequestError, TimeoutError) as exc:
            raise APIError(503, "Cloud storage cannot be reached. Your work has not synced yet. Keep this page open and retry shortly.",
                           "CLOUD_CONNECTION_UNAVAILABLE", retryable=True) from exc
        if response.status_code == 204:
            return []
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if not response.is_success:
            raise cloud_error(response.status_code, payload.get("code", "") if isinstance(payload, dict) else "")
        if not isinstance(payload, list):
            raise APIError(502, "Cloud storage returned an incomplete response. Keep this page open and retry.",
                           "CLOUD_INVALID_RESPONSE", retryable=True)
        return payload

    async def read(self, token, collection, record_id=None):
        filters = {"collection": f"eq.{collection}", "select": RECORD_COLUMNS}
        if record_id is None:
            filters.update({"order": "updated_at.desc", "limit": 500})
        else:
            filters.update({"id": f"eq.{record_id}", "limit": 1})
        return await self.query(token, "GET", filters)

    async def save(self, token, collection, record_id, data, now):
        return await self.query(token, "POST", {"on_conflict": "workspace_hash,collection,id"},
                                {"collection": collection, "id": record_id, "data": data, "updated_at": now})

    async def delete(self, token, collection, record_id=None, query=None):
        filters = {"collection": f"eq.{collection}"}
        if record_id is not None:
            filters["id"] = f"eq.{record_id}"
        if query is not None:
            filters["data->>query"] = f"eq.{query}"
        return await self.query(token, "DELETE", filters)


class WorkspaceStore:
    def __init__(self, database, cloud=None):
        self.database = database
        self.cloud = cloud
        self.initialized = False
        self.init_lock = asyncio.Lock()
        self.sqlite_slots = asyncio.Semaphore(12)
        self.locks = {}
        self.read_executor = None
        self.reader = None

    def connect(self):
        connection = sqlite3.connect(self.database, timeout=5)
        connection.row_factory = sqlite3.Row
        return connection

    def init_sqlite(self):
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.executescript(SQL_SCHEMA)

    async def ensure_local(self):
        if not self.initialized:
            async with self.init_lock:
                if not self.initialized:
                    await asyncio.to_thread(self.init_sqlite)
                    self.initialized = True

    async def local(self, operation):
        await self.ensure_local()

        def work():
            with closing(self.connect()) as connection, connection:
                return operation(connection)

        async with self.sqlite_slots:
            return await asyncio.to_thread(work)

    async def read_local(self, owner, collection, record_id=None):
        await self.ensure_local()
        if self.read_executor is None:
            self.read_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="workspace-reader")

        def read():
            if self.reader is None:
                self.reader = self.connect()
                self.reader.execute("PRAGMA query_only=ON")
            return self.select(self.reader, owner, collection, record_id)

        async with self.sqlite_slots:
            return await asyncio.get_running_loop().run_in_executor(self.read_executor, read)

    async def close(self):
        if self.read_executor is not None:
            if self.reader is not None:
                await asyncio.get_running_loop().run_in_executor(self.read_executor, self.reader.close)
            self.read_executor.shutdown()

    @asynccontextmanager
    async def serialize(self, key):
        lock, refs = self.locks.get(key, (asyncio.Lock(), 0))
        self.locks[key] = lock, refs + 1
        try:
            async with lock:
                yield
        finally:
            _, remaining = self.locks[key]
            if remaining <= 1:
                del self.locks[key]
            else:
                self.locks[key] = lock, remaining - 1

    @staticmethod
    def select(connection, owner, collection, record_id=None):
        scoped = "SELECT " + RECORD_COLUMNS + " FROM workspace_records WHERE workspace_hash=? AND collection=?"
        if record_id is None:
            return connection.execute(scoped + " ORDER BY updated_at DESC LIMIT 500", (owner, collection)).fetchall()
        return connection.execute(scoped + " AND id=? LIMIT 1", (owner, collection, record_id)).fetchall()

    async def list(self, token, collection):
        check(collection)
        rows = await self.cloud.read(token, collection) if self.cloud else await self.read_local(sha256(token), collection)
        return [unpack(row) for row in rows]

    async def get(self, token, collection, record_id):
        check(collection, record_id)
        rows = await self.cloud.read(token, collection, record_id) if self.cloud else await self.read_local(sha256(token), collection, record_id)
        return unpack(rows[0]) if rows else None

    @staticmethod
    def project_record(before, data, project, attach, read_project):
        should_attach = project and (before is None or attach) and not is_project(data)
        if should_attach and not is_project(read_project(project)):
            raise APIError(400, "Choose an available research project before saving.")
        return linked_data(before, data, project if should_attach else "", attach=attach)

    async def write(self, token, collection, record_id, data, project="", *, attach=False):
        check(collection, record_id, data, writing=True)
        if self.cloud:
            async with self.serialize((sha256(token), collection, record_id)):
                before = await self.get(token, collection, record_id)
                selected = await self.get(token, "projects", project) if project and (before is None or attach) and not is_project(data) else None
                value = self.project_record(before, data, project, attach, lambda _id: selected)
                check(collection, record_id, value, writing=True)
                now = utc_now()
                await self.cloud.save(token, collection, record_id, {**value, "id": record_id}, now)
        else:
            owner = sha256(token)

            def operation(connection):
                connection.execute("BEGIN IMMEDIATE")

                def existing(scope, item):
                    rows = self.select(connection, owner, scope, item)
                    return unpack(rows[0]) if rows else None

                value = self.project_record(existing(collection, record_id), data, project, attach,
                                            lambda item: existing("projects", item))
                check(collection, record_id, value, writing=True)
                now = utc_now()
                connection.execute(
                    """INSERT INTO workspace_records(workspace_hash,collection,id,data,created_at,updated_at)
                    VALUES(?,?,?,?,?,?) ON CONFLICT(workspace_hash,collection,id)
                    DO UPDATE SET data=excluded.data,updated_at=excluded.updated_at""",
                    (owner, collection, record_id, compact_json({**value, "id": record_id}).decode(), now, now),
                )
                return now
            now = await self.local(operation)
        return {"ok": True, "id": record_id, "updatedAt": now}

    async def remove(self, token, collection, record_id):
        check(collection, record_id)
        if self.cloud:
            async with self.serialize((sha256(token), collection, record_id)):
                await self.cloud.delete(token, collection, record_id)
        else:
            def delete(connection):
                connection.execute("DELETE FROM workspace_records WHERE workspace_hash=? AND collection=? AND id=?",
                                   (sha256(token), collection, record_id))
            await self.local(delete)
        return {"ok": True}

    async def clear_history(self, token, record_id=None):
        record = await self.get(token, "searches", record_id) if record_id is not None else None
        if record_id is not None and record is None:
            return {"ok": True}
        query = record.get("query") if record else None
        if record and not (isinstance(query, str) and query):
            return await self.remove(token, "searches", record_id)
        if query is not None and js_length(query) > 500:
            raise APIError(400, "Invalid search query.")
        if self.cloud:
            await self.cloud.delete(token, "searches", query=query)
        else:
            def delete(connection):
                where = "DELETE FROM workspace_records WHERE workspace_hash=? AND collection='searches'"
                if query is None:
                    connection.execute(where, (sha256(token),))
                else:
                    connection.execute(where + " AND json_extract(data,'$.query')=?", (sha256(token), query))
            await self.local(delete)
        return {"ok": True}


def raw_segments(request):
    # ASGI decodes %2F in the route path. Split the raw URL first so DOI-based IDs survive.
    raw = request.scope.get("raw_path")
    path = raw.decode("ascii") if raw else request.url.path
    return [unquote(segment, errors="strict") for segment in path.removesuffix("/").split("/")[1:]]


async def workspace_api(request: Request, store: WorkspaceStore):
    """Return a response for known workspace endpoints, or None for legacy routing."""
    try:
        parts = raw_segments(request)
    except (UnicodeError, ValueError) as exc:
        raise APIError(400, "Invalid record ID.") from exc
    if len(parts) < 2 or parts[0].lower() != "api":
        return None
    group, rest = parts[1].lower(), parts[2:]
    method = "GET" if request.method == "HEAD" else request.method
    handled = {
        "records": {("GET", 1), ("GET", 2), ("PUT", 2), ("DELETE", 2)},
        "project-items": {("POST", 2)},
        "drafts": {("GET", 0), ("PUT", 1)},
        "history": {("GET", 0), ("DELETE", 0), ("DELETE", 1)},
        "library": {("GET", 0), ("POST", 0), ("DELETE", 1)},
    }
    if (method, len(rest)) not in handled.get(group, ()) or not all(rest):
        return None
    data = await request_json(request) if method in {"POST", "PUT"} else {}
    if group == "library" and method == "POST" and not (
            isinstance(data, dict) and isinstance(data.get("id"), str) and isinstance(data.get("title"), str)):
        raise APIError(400, "A paper ID and title are required.")
    if group == "drafts" and method == "PUT" and not (
            isinstance(data, dict) and isinstance(data.get("title"), str) and isinstance(data.get("content"), str)):
        raise APIError(400, "A title and content are required.")
    if group == "project-items" and not (
            isinstance(data, dict) and isinstance(data.get("projectId"), str) and data["projectId"]):
        raise APIError(400, "Choose a project.")
    token = workspace_token(request)
    project = request.headers.get("x-research-project", "")
    if group == "project-items":
        return JSONResponse(await store.write(token, *rest, {}, data["projectId"], attach=True))
    if group == "history":
        result = (await store.list(token, "searches"))[:30] if method == "GET" else await store.clear_history(token, *rest)
        return JSONResponse(result)
    if group == "records":
        if method == "GET" and len(rest) == 1:
            result = await store.list(token, rest[0])
        elif method == "GET":
            result = await store.get(token, *rest)
            if result is None:
                raise APIError(404, "This record is not in your browser workspace.")
        elif method == "PUT":
            result = await store.write(token, *rest, data, project)
        else:
            result = await store.remove(token, *rest)
        return JSONResponse(result)
    collection = "papers" if group == "library" else "drafts"
    if method == "GET":
        records = await store.list(token, collection)
        extra, key = ("savedAt", "createdAt") if group == "library" else ("updated_at", "updatedAt")
        return JSONResponse([{**record, extra: record[key]} for record in records])
    if method == "DELETE":
        return JSONResponse(await store.remove(token, collection, rest[0]))
    if method == "POST":
        return JSONResponse(await store.write(token, collection, data["id"], data, project), status_code=201)
    return JSONResponse(await store.write(token, collection, rest[0], data, project))
