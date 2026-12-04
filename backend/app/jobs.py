import asyncio
import json
import logging
import math
import sqlite3
from contextlib import closing, suppress
from datetime import datetime, timedelta, timezone

import httpx

from .config import LOOPBACK, origin
from .core import APIError, compact_json, sha256, utc_now
from .science_storage import ScientificRest

TABLE = "zntx_scientific_jobs"
KIND = "molecule"
LOGGER = logging.getLogger("scrapetx.jobs")
MUTABLE = {"title", "status", "stage", "progress", "attempt", "lease_until", "result", "error"}


def lease_deadline():
    return (datetime.now(timezone.utc) + timedelta(seconds=145)).isoformat(timespec="milliseconds").replace("+00:00", "Z")


class LostLease(Exception):
    pass


class MoleculeJobs:
    """Use the legacy job rows and revision compare-and-set protocol."""

    def __init__(self, settings, client):
        self.path = settings.scientific_directory / "jobs.sqlite"
        self.rest = None
        mode = settings.values.get("SCIENTIFIC_STORAGE") or "sqlite"
        if mode == "supabase":
            self.rest = ScientificRest.from_settings(settings, client)
        elif mode != "sqlite":
            raise ValueError("SCIENTIFIC_STORAGE must be sqlite or supabase.")

    @staticmethod
    def restore(row):
        if row is None:
            return None
        result = dict(row)
        for field in ("input", "result", "usage_log"):
            if isinstance(result.get(field), str):
                result[field] = json.loads(result[field])
        return result

    async def sql(self, query, args):
        if not self.path.is_file():
            return []

        def run():
            with closing(sqlite3.connect(self.path, timeout=3)) as connection, connection:
                connection.row_factory = sqlite3.Row
                return [self.restore(row) for row in connection.execute(query, args).fetchall()]
        return await asyncio.to_thread(run)

    async def scan(self, expired=False):
        now = utc_now()
        status = "running" if expired else "queued"
        order = "lease_until" if expired else "created_at,id"
        if self.rest:
            filters = {"kind": "eq." + KIND, "status": "eq." + status, "order": order, "limit": 12}
            if expired:
                filters["lease_until"] = "lte." + now
            return await self.rest.query(TABLE, params=filters)
        where = " AND lease_until<=?" if expired else ""
        return await self.sql("SELECT * FROM " + TABLE + " WHERE kind=? AND status=?" + where + " ORDER BY " + order + " LIMIT 12",
                              (KIND, status, now) if expired else (KIND, status))

    async def snapshot(self, row):
        if self.rest:
            values = await self.rest.query(TABLE, params={
                "workspace_hash": "eq." + row["workspace_hash"], "id": "eq." + row["id"], "kind": "eq." + KIND, "limit": 1,
            })
        else:
            values = await self.sql("SELECT * FROM " + TABLE + " WHERE workspace_hash=? AND id=? AND kind=?",
                                    (row["workspace_hash"], row["id"], KIND))
        return values[0] if values else None

    async def patch(self, previous, delta):
        if set(delta) - MUTABLE:
            raise ValueError("Invalid scientific job update.")
        update = {**delta, "revision": previous["revision"] + 1, "updated_at": utc_now()}
        owner, job_id, revision = (previous[k] for k in ("workspace_hash", "id", "revision"))
        if self.rest:
            result = await self.rest.query(TABLE, "PATCH", {
                "workspace_hash": "eq." + owner, "id": "eq." + job_id, "revision": "eq." + str(revision),
                "kind": "eq." + KIND,
            }, update)
        else:
            columns = ",".join(key + "=?" for key in update)
            values = [compact_json(value).decode() if key == "result" and value is not None else value
                      for key, value in update.items()]
            result = await self.sql("UPDATE " + TABLE + " SET " + columns
                                    + " WHERE workspace_hash=? AND id=? AND revision=? AND kind=? RETURNING *",
                                    (*values, owner, job_id, revision, KIND))
        return result[0] if result else None


class MoleculeWorker:
    def __init__(self, settings, client, compatibility_client):
        self.jobs = MoleculeJobs(settings, client)
        self.client = client
        self.compatibility_client = compatibility_client
        self.token = settings.values.get("SCIENTIFIC_SERVICE_TOKEN", "")
        self.science = origin(settings.values.get("SCIENTIFIC_SERVICE_URL", ""),
                              private_hosts=LOOPBACK | {"scientific-service"}, public_https=True)
        self.legacy = settings.legacy_origin
        self.internal = settings.token
        if not (self.science and len(self.token) >= 32 and self.legacy and self.internal):
            raise ValueError("Configure the private scientific service and compatibility service for the Python job worker.")
        self.active = {}
        self.polling = None
        self.stopping = False

    def start(self):
        self.polling = asyncio.create_task(self.pump())

    async def close(self):
        self.stopping = True
        if self.polling:
            self.polling.cancel()
            with suppress(asyncio.CancelledError):
                await self.polling
        remaining = list(self.active.values())
        for task in remaining:
            task.cancel()
        await asyncio.gather(*remaining, return_exceptions=True)

    async def pump(self):
        ready = False
        database_unavailable = False
        while True:
            try:
                if not ready:
                    legacy = await self.compatibility_client.get(self.legacy + "/api/health",
                        headers={"X-Scrapetx-Internal": self.internal}, timeout=1.5)
                    science = await self.client.get(self.science + "/v1/health",
                        headers={"Authorization": "Bearer " + self.token}, timeout=1.5)
                    ready = legacy.is_success and science.is_success
                    if not ready:
                        await asyncio.sleep(.75)
                        continue
                for row in await self.jobs.scan(expired=True):
                    identity = (row["workspace_hash"], row["id"])
                    if identity not in self.active:
                        await self.jobs.patch(row, {"status": "failed", "stage": "Interrupted", "lease_until": None,
                                                    "error": "A prior attempt stopped before it finished. Retry this job."})
                if not self.active:
                    for row in await self.jobs.scan():
                        if self.active:
                            break
                        identity = (row["workspace_hash"], row["id"])
                        if identity in self.active or row["attempt"] >= 3:
                            continue
                        claimed = await self.jobs.patch(row, {"status": "running", "stage": "Preparing inputs", "progress": 5,
                                                             "attempt": row["attempt"] + 1, "lease_until": lease_deadline()})
                        if claimed:
                            task = asyncio.create_task(self.run(claimed))
                            self.active[identity] = task
                            task.add_done_callback(lambda _task, key=identity: self.active.pop(key, None))
                database_unavailable = False
            except httpx.HTTPError:
                await asyncio.sleep(.75)
                continue
            except (APIError, sqlite3.Error, OSError):
                if not database_unavailable:
                    LOGGER.warning("scientific_job_storage_unavailable")
                    database_unavailable = True
            await asyncio.sleep(.75 if self.jobs.rest else .25)

    async def run(self, claim):
        current = claim

        async def change(delta):
            nonlocal current
            updated = await self.jobs.patch(current, delta)
            if updated is None:
                raise LostLease
            current = updated

        async def progress(value, stage):
            await change({"progress": value, "stage": stage})

        async def monitor():
            while True:
                await asyncio.sleep(.8 if self.jobs.rest else .25)
                row = await self.jobs.snapshot(claim)
                if not row or row["status"] != "running" or row["attempt"] != claim["attempt"]:
                    return

        run = asyncio.create_task(self.calculate(claim, progress))
        watch = asyncio.create_task(monitor())
        error = None
        try:
            async with asyncio.timeout(120):
                done, _ = await asyncio.wait({run, watch}, return_when=asyncio.FIRST_COMPLETED)
                if watch in done:
                    watch.result()
                    return
                result = run.result()
                await change({"status": "completed", "stage": "Complete", "progress": 100, "lease_until": None,
                              "title": result["title"], "result": result})
        except LostLease:
            return
        except TimeoutError:
            error = "Processing stopped or exceeded its time limit."
        except asyncio.CancelledError:
            if self.stopping:
                error = "The server stopped during processing. Retry this job."
        except (APIError, httpx.HTTPError) as exc:
            error = str(exc) if isinstance(exc, APIError) else "The private scientific service is unavailable. Check that it is running."
        except Exception as exc:
            LOGGER.warning("molecule_job_failed %s", type(exc).__name__)
            error = "Scientific processing could not finish. Retry the job."
        finally:
            for task in (run, watch):
                if not task.done():
                    task.cancel()
            await asyncio.gather(run, watch, return_exceptions=True)
            if error:
                with suppress(LostLease, APIError, sqlite3.Error, OSError):
                    await change({"status": "failed", "stage": "Needs attention", "lease_until": None, "error": error[:300]})

    async def resolve(self, data):
        response = await self.compatibility_client.get(
            self.legacy + "/api/biomedical/drugs", headers={"X-Scrapetx-Internal": self.internal},
            params={"q": data["query"]}, timeout=30, follow_redirects=False,
        )
        result = response.json() if response.is_success else {}
        match = next((candidate for candidate in result.get("results", []) if str(candidate.get("cid")) == data["cid"]), {})
        if not match.get("smiles"):
            raise APIError(404, "This compound no longer returns a matching source structure. Choose it again from the lookup.")
        chembl = match.get("chemblId") or ""
        source = {"provider": "PubChem", "identity": "CID " + data["cid"],
                  "url": "https://pubchem.ncbi.nlm.nih.gov/compound/" + data["cid"], "inchiKey": match.get("inchiKey"),
                  "retrievedAt": result.get("retrievedAt"), "notation": "Isomeric SMILES" if match.get("isomericSmiles") else "Connectivity SMILES",
                  "chemblId": chembl if chembl.upper().startswith("CHEMBL") and chembl[6:].isdigit() else None}
        return match.get("isomericSmiles") or match["smiles"], match.get("name") or data.get("label"), source

    async def calculate(self, job, progress):
        data = job["input"]
        smiles, label = data.get("smiles"), data.get("label")
        source = {"provider": "Supplied structure", "url": "", "identity": "SMILES SHA-256"}
        if data.get("cid"):
            await progress(24, "Resolving the compound record")
            smiles, label, source = await self.resolve(data)
        await progress(55, "Validating and calculating descriptors")
        timeout = httpx.Timeout(53, connect=4)
        async with self.client.stream("POST", self.science + "/v1/molecule", headers={"Authorization": "Bearer " + self.token},
                                      json={"smiles": smiles, "details": False}, timeout=timeout, follow_redirects=False) as response:
            body = bytearray()
            limit = 4 * 1024 * 1024 if response.is_success else 16_384
            async for chunk in response.aiter_bytes():
                if len(body) + len(chunk) > limit:
                    raise APIError(502, "The scientific parser exceeded its response limit.")
                body.extend(chunk)
            output = json.loads(body)
            if not response.is_success:
                detail = output.get("detail") if isinstance(output, dict) else None
                message = detail if isinstance(detail, str) and response.status_code != 401 else "The private scientific service rejected the request."
                raise APIError(response.status_code, message.replace(self.token, "[redacted]")[:300])
        properties, drawing = output.get("properties"), output.get("svg")
        if (not isinstance(properties, list) or any(not isinstance(item, dict) or type(item.get("value")) not in {int, float}
                or not math.isfinite(item["value"]) for item in properties)
                or not isinstance(drawing, str) or "<svg" not in drawing or len(drawing.encode()) > 250_000):
            raise APIError(502, "The structure result was incomplete.")
        evidence = {**source, "smiles": smiles, "digest": sha256(smiles)}
        return {**output, "title": (label or "").strip() or "Molecular calculation", "source": evidence, "dataKind": "calculated",
                "properties": [{**item, "dataKind": "calculated", "evidence": evidence} for item in properties], "figureId": "structure"}
