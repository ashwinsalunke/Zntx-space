import asyncio
import json
import logging
import math
import os
import re
import sqlite3
import time
from contextlib import closing, suppress

import httpx
from starlette.responses import JSONResponse

from .core import APIError, compact_json, sha256, utc_now, workspace_token

LOGGER = logging.getLogger("scrapetx.docking")
RUN_ID = re.compile(r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}\Z", re.I)
ACTIVE = {"queued", "running"}
GENERIC_ERROR = "Docking could not complete this operation. Please try again."
ENGINE_ERROR = "AutoDock Vina could not complete this run. Check the prepared structures, atom types and binding-site box."
TIMEOUT_ERROR = "Docking exceeded its time limit. Use a smaller ligand or search box and try again."


class Docking:
    """Own the queue and terminal state while the existing Vina adapter runs privately."""

    def __init__(self, settings, private, deadline=120, *, beta=None):
        self.root = settings.root / ".data" / "docking"
        self.db = self.root / "jobs.sqlite"
        self.private = private
        self.origin = settings.legacy_origin
        self.token = settings.token
        self.deadline = deadline
        self.beta = beta
        self.active = None
        self.task = None
        self.loop = None
        self.stopping = False

    async def read(self, query, args=()):
        return await self.operation(lambda db: [(scope, json.loads(manifest)) for scope, manifest in db.execute(query, args)], [])

    async def operation(self, action, empty=None):
        if not self.db.is_file():
            return empty

        def call():
            with closing(sqlite3.connect(self.db, timeout=3)) as db, db:
                return action(db)

        return await asyncio.to_thread(call)

    async def save(self, owner, job, old_status):
        def update(db):
            cursor = db.execute("UPDATE jobs SET status=?,manifest=? WHERE id=? AND scope=? AND status=?",
                                (job["status"], compact_json(job).decode(), job["id"], owner, old_status))
            return cursor.rowcount == 1
        return await self.operation(update, False)

    async def status_counts(self):
        return await self.operation(lambda db: dict(db.execute("SELECT status,count(*) FROM jobs GROUP BY status")), {})

    async def start(self):
        await self.recover("failed", "The docking server restarted before this run completed. Start a new run.")
        self.loop = asyncio.create_task(self.worker())

    async def recover(self, status, message):
        for owner, job in await self.read("SELECT scope,manifest FROM jobs WHERE status IN ('queued','running')"):
            await self.save(owner, {**job, "status": status, "error": message, "completedAt": utc_now()}, job["status"])

    async def close(self):
        self.stopping = True
        if self.loop:
            self.loop.cancel()
            with suppress(asyncio.CancelledError):
                await self.loop
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        await self.recover("cancelled", "Docking was cancelled when the server stopped.")

    async def worker(self):
        while True:
            try:
                for owner, job in await self.read("SELECT scope,manifest FROM jobs WHERE status='queued' ORDER BY created_at LIMIT 2"):
                    identity = job["id"]
                    if not RUN_ID.fullmatch(identity) or not (self.root / "runs" / identity / ".ready").is_file():
                        continue
                    if self.beta:
                        try:
                            await self.beta.require_owner(owner)
                        except APIError:
                            await self.save(owner, {**job, "status": "cancelled", "completedAt": utc_now(),
                                "error": "This private beta account is inactive."}, job["status"])
                            continue
                    running = {**job, "status": "running", "startedAt": utc_now()}
                    if not await self.save(owner, running, "queued"):
                        continue
                    self.active = (owner, identity)
                    self.task = asyncio.create_task(self.execute(owner, running))
                    try:
                        await asyncio.shield(self.task)
                    except asyncio.CancelledError:
                        if self.stopping:
                            raise
                    finally:
                        self.active = None
                        if self.task.done():
                            self.task = None
                    break
            except (sqlite3.Error, OSError, ValueError) as exc:
                LOGGER.warning("docking_queue_unavailable %s", type(exc).__name__)
            await asyncio.sleep(.45)

    async def call_engine(self, owner, job_id):
        for retry in range(6):
            response = await self.private.post(self.origin + "/_private/docking/execute", json={"owner": owner, "id": job_id},
                                               headers={"X-Scrapetx-Internal": self.token}, follow_redirects=False)
            if response.is_success and len(response.content) <= 8192:
                return response.json()["energies"]
            if response.status_code == 409 and retry < 5:
                await asyncio.sleep(.35)
                continue
            try:
                code = response.json().get("code") if len(response.content) <= 8192 else None
            except ValueError:
                code = None
            if code == "ENGINE_TIMEOUT":
                raise TimeoutError
            raise APIError(502, ENGINE_ERROR)

    def write_results(self, job):
        directory = self.root / "runs" / job["id"]
        poses, log = (directory / name for name in ("poses.pdbqt", "run.log"))
        if not 0 < poses.stat().st_size <= 2_000_000 or b"VINA RESULT" not in poses.read_bytes() or log.stat().st_size > 2_000_000:
            raise ValueError("Invalid engine files")
        result = {**job, "status": "completed"}
        header = "mode,affinity_kcal_mol,rmsd_lower_angstrom,rmsd_upper_angstrom\n"
        def csv_value(value):
            return str(int(value)) if isinstance(value, float) and value.is_integer() else str(value)

        formatted = "".join(",".join(csv_value(row[key]) for key in ("mode", "affinity", "rmsdLower", "rmsdUpper")) + "\n"
                            for row in job["energies"])
        for filename, text in (("report.json", json.dumps(result, ensure_ascii=False, indent=2)), ("scores.csv", header + formatted)):
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
            with os.fdopen(os.open(directory / filename, flags, 0o600), "w", encoding="utf-8") as content:
                content.write(text)

    async def execute(self, owner, job):
        start = time.monotonic()
        try:
            async with asyncio.timeout(self.deadline):
                energies = await self.call_engine(owner, job["id"])
                if not isinstance(energies, list) or not 1 <= len(energies) <= job["parameters"]["numModes"]:
                    raise ValueError("Invalid engine scores")
                for index, row in enumerate(energies, 1):
                    if (not isinstance(row, dict) or row.get("mode") != index
                            or not all(type(row.get(key)) in {int, float} and math.isfinite(row[key])
                                       for key in ("affinity", "rmsdLower", "rmsdUpper"))
                            or not 0 <= row["rmsdLower"] <= row["rmsdUpper"]):
                        raise ValueError("Invalid engine scores")
                result = {**job, "energies": energies, "durationMs": round((time.monotonic() - start) * 1000), "completedAt": utc_now()}
                await asyncio.to_thread(self.write_results, result)
                await self.save(owner, {**result, "status": "completed"}, "running")
        except asyncio.CancelledError:
            if self.stopping:
                await self.save(owner, {**job, "status": "cancelled", "completedAt": utc_now(),
                                        "error": "Docking was cancelled when the server stopped."}, "running")
            raise
        except (ValueError, TypeError, KeyError, OSError, APIError, httpx.HTTPError, TimeoutError) as exc:
            error = TIMEOUT_ERROR if isinstance(exc, TimeoutError) else ENGINE_ERROR
            await self.save(owner, {**job, "status": "failed", "completedAt": utc_now(), "error": error}, "running")

    async def dispatch(self, request, path):
        parts = path.split("/")
        method = "GET" if request.method == "HEAD" else request.method
        listing = path.lower() == "jobs" and method == "GET"
        detail = parts[0].lower() == "jobs" and (method == "GET" and len(parts) == 2 or
                  method == "POST" and len(parts) == 3 and parts[2].lower() == "cancel")
        if not (listing or detail):
            return None
        # The legacy router returns a plain workspace-token error at its top boundary.
        owner = sha256(workspace_token(request))
        if listing:
            rows = await self.read("SELECT scope,manifest FROM jobs WHERE scope=? ORDER BY created_at DESC LIMIT 30", (owner,))
            return JSONResponse([job for _, job in rows])
        job_id = parts[1]
        query = "SELECT scope,manifest FROM jobs WHERE id=? AND scope=?"
        for _ in range(5):
            rows = await self.read(query, (job_id, owner)) if RUN_ID.fullmatch(job_id) else []
            if not rows:
                raise APIError(404, "Docking run not found in this workspace.", "DOCKING_ERROR")
            job = rows[0][1]
            if method == "GET" or job["status"] not in ACTIVE:
                return JSONResponse(job)
            cancelled = {**job, "status": "cancelled", "completedAt": utc_now(), "error": "Docking was cancelled."}
            if await self.save(owner, cancelled, job["status"]):
                if self.active == (owner, job_id) and self.task:
                    self.task.cancel()
                return JSONResponse(cancelled)
        raise APIError(409, GENERIC_ERROR, "DOCKING_ERROR")
