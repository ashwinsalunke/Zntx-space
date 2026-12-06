import asyncio
import json
import math
import re

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.responses import JSONResponse

from .ai import private_credential
from .config import INTERNAL_TOKEN, LOOPBACK, origin
from .core import APIError, request_json, sha256, utc_now, workspace_token
from .jobs import DELEGATED_KINDS, JOB_ID, PARSER_VERSION, SOURCE_BYTES, JobRunner, field, new_job, serial_job
from .knowledge_graph.service import GraphService
from .science_storage import ScientificJobs
from .scientific_report import assemble_report, extraction_signature, report_inputs
from .workspace import is_project


def get_ids(value, cap, required=False):
    if (not isinstance(value, list) or not int(required) <= len(value) <= cap
            or any(not isinstance(item, str) or not JOB_ID.fullmatch(item) for item in value)):
        raise APIError(400, "Choose up to four documents and three completed molecular calculations.")
    return sorted(set(value))


class PreparedJob(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    id: str = Field(pattern=r"^[a-f0-9]{64}$")
    workspace_hash: str = Field(pattern=r"^[a-f0-9]{64}$")
    project_id: str = Field(max_length=512)
    parent_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    kind: str
    title: str = Field(max_length=320)
    input: dict
    input_bytes: int = Field(ge=0, le=SOURCE_BYTES)


class ScienceAPI:
    def __init__(self, settings, client, private, ai, *, beta=None):
        self.legacy = settings.legacy_origin
        self.key = settings.token
        self.token = settings.values.get("SCIENTIFIC_SERVICE_TOKEN", "")
        raw_url = settings.values.get("SCIENTIFIC_SERVICE_URL", "")
        try:
            self.base = origin(raw_url, private_hosts=LOOPBACK | {"scientific-service"}, public_https=True) if INTERNAL_TOKEN.fullmatch(self.token) else ""
        except ValueError:
            self.base = ""
        self.private, self.client, self.ai = private, client, ai
        self.store = ScientificJobs(settings, client)
        self.beta = beta
        self.native = settings.values.get("SCRAPETX_PYTHON_SCIENCE") == "1"
        self.runner = JobRunner(settings, self.store, self.run_job, native=bool(self.base),
                                kind=None if self.native else "molecule", concurrency=2 if self.native else 1,
                                delegate_ready=self.delegate_ready, publish_graph=self.publish_graph if self.native else None,
                                beta=beta)
        self.knowledge_graph = GraphService(self) if self.native else None

    @property
    def ai_enabled(self):
        return self.ai.config.configured and self.ai.config.adapter == "google"

    async def delegate_ready(self):
        if not self.legacy:
            return False
        try:
            async with self.private.stream("GET", self.legacy + "/_private/scientific/ready",
                                           headers={"X-Scrapetx-Internal": self.key}, timeout=2,
                                           follow_redirects=False) as response:
                return response.status_code == 204
        except httpx.RequestError:
            return False

    async def processor(self, route, payload=None):
        if not self.base:
            raise APIError(503, "Configure and start the private scientific service.")
        try:
            async with self.client.stream("GET" if payload is None else "POST", self.base + "/v1/" + route,
                                          json=payload, headers={"Authorization": "Bearer " + self.token},
                                          timeout=httpx.Timeout(2.5 if payload is None else 53, connect=2.5), follow_redirects=False) as response:
                limit = 4 * 1024 * 1024 if response.is_success and payload else 16_384
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(data) + len(chunk) > limit:
                        raise APIError(502, "The scientific parser exceeded its response limit.")
                    data.extend(chunk)
                parsed = json.loads(data)
                if not response.is_success:
                    if response.status_code == 401:
                        raise APIError(503, "The private scientific service rejected authentication.")
                    detail = parsed.get("detail") if isinstance(parsed, dict) else None
                    raise APIError(response.status_code, detail.replace(self.token, "[redacted]")[:300] if isinstance(detail, str)
                                   else "The scientific parser rejected this input.")
                if not isinstance(parsed, dict):
                    raise APIError(502, "The private scientific service returned an incomplete response.")
                return parsed
        except httpx.TimeoutException as exc:
            raise APIError(503, "The private scientific service timed out. Retry or use smaller inputs.") from exc
        except (httpx.RequestError, ValueError) as exc:
            raise APIError(503, "The private scientific service is unavailable. Check that it is running.") from exc

    async def molecule(self, row, progress):
        data = row["input"]
        smiles, label = data.get("smiles"), data.get("label")
        source = {"provider": "Supplied structure", "url": "", "identity": "SMILES SHA-256"}
        if cid := data.get("cid"):
            await progress(24, "Resolving the compound record")
            response = await self.private.get(self.legacy + "/api/biomedical/drugs", headers={"X-Scrapetx-Internal": self.key},
                                              params={"q": data["query"]}, timeout=30, follow_redirects=False)
            candidate = response.json() if response.is_success else {}
            match = next((item for item in candidate.get("results", []) if str(item.get("cid")) == cid), {})
            if not match.get("smiles"):
                raise APIError(404, "This compound no longer returns a matching source structure. Choose it again from the lookup.")
            chembl = match.get("chemblId") or ""
            source = {"provider": "PubChem", "identity": "CID " + cid, "url": "https://pubchem.ncbi.nlm.nih.gov/compound/" + cid,
                      "inchiKey": match.get("inchiKey") or None, "retrievedAt": candidate.get("retrievedAt"),
                      "notation": "Isomeric SMILES" if match.get("isomericSmiles") else "Connectivity SMILES",
                      "chemblId": chembl if re.fullmatch(r"CHEMBL[0-9]+", chembl, re.I) else None}
            smiles, label = match.get("isomericSmiles") or match["smiles"], match.get("name") or label
        await progress(55, "Validating and calculating descriptors")
        output = await self.processor("molecule", {"smiles": smiles, "details": False})
        properties, drawing = output.get("properties"), output.get("svg")
        if (not isinstance(properties, list) or any(not isinstance(item, dict) or type(item.get("value")) not in {int, float}
                or not math.isfinite(item["value"]) for item in properties)
                or not isinstance(drawing, str) or "<svg" not in drawing or len(drawing.encode()) > 250_000):
            raise APIError(502, "The structure result was incomplete.")
        evidence = {**source, "smiles": smiles, "digest": sha256(smiles)}
        return {**output, "title": field(label or "", 320, "Molecular calculation"), "source": evidence, "dataKind": "calculated",
                "properties": [{**item, "dataKind": "calculated", "evidence": evidence} for item in properties], "figureId": "structure"}

    async def run_job(self, row, progress, usage):
        if row["kind"] == "molecule":
            return await self.molecule(row, progress)
        if row["kind"] == "report":
            return await assemble_report(row, self.store, self.ai, progress, usage)
        if row["kind"] == "knowledge-graph":
            return await self.knowledge_graph.run(row, progress, usage)
        packet = {key: row[key] for key in ("workspace_hash", "id", "attempt", "revision")}
        headers = {"X-Scrapetx-Internal": self.key}
        if self.beta:
            headers["X-Scrapetx-Workspace-Hash"] = row["workspace_hash"]
        async with self.private.stream("POST", self.legacy + "/_private/scientific/execute", headers=headers, json=packet,
                                       timeout=httpx.Timeout(120, connect=3), follow_redirects=False) as response:
            if not response.is_success or not response.headers.get("content-type", "").startswith("application/x-ndjson"):
                raise APIError(503, "The scientific compatibility processor is unavailable. Retry shortly.")
            pending = bytearray()
            total = 0
            async for chunk in response.aiter_bytes():
                total += len(chunk)
                if total > 12 * 1024 * 1024:
                    raise APIError(502, "The scientific result exceeded its response limit.")
                pending.extend(chunk)
                while (separator := pending.find(b"\n")) >= 0:
                    update = json.loads(pending[:separator])
                    del pending[:separator + 1]
                    if update.get("type") == "result" and isinstance(update.get("result"), dict):
                        return update["result"]
                    if update.get("type") == "error" and isinstance(update.get("message"), str):
                        raise APIError(502, update["message"][:300])
                    if update.get("type") == "progress" and type(update.get("progress")) is int and 0 <= update["progress"] <= 99:
                        await progress(update["progress"], field(update.get("stage"), 120))
            raise APIError(502, "The scientific compatibility processor did not return a complete result. Retry the job.")

    async def publish_graph(self, row, result):
        return await self.knowledge_graph.store.publish(row, result)

    async def status(self):
        try:
            health = await self.processor("health") if self.base else {}
        except APIError:
            health = {}
        return {"configured": bool(self.base), "ready": health.get("version") == PARSER_VERSION,
                "features": {**{key: bool(health.get(key)) for key in ("jats", "datasets", "pdf", "rdkit")}, "ai": self.ai_enabled},
                "storage": self.store.mode, "maxBytes": SOURCE_BYTES, "maxFiles": 8, "intelligence": {
                    "local": bool(self.base), "publicSearch": bool(self.legacy), "embeddings": self.ai.config.can_embed},
                "figureIntelligence": {"regions": bool(health.get("figureRegions")), "recognition": bool(health.get("chemicalRecognition")),
                                       "interpretation": self.ai_enabled}}

    async def confirm_project(self, request, token, project):
        if project and not is_project(await request.app.state.workspaces.get(token, "projects", project)):
            raise APIError(404, "Choose a project in your workspace.")

    async def dispatch(self, request, path):
        method = "GET" if request.method == "HEAD" else request.method
        original = path.split("/")
        path = path.lower()
        parts = path.split("/")
        top = (method, path) in {("GET", "status"), ("GET", "jobs"), ("POST", "molecules"), ("POST", "reports")}
        job_route = parts[0] == "jobs" and (method == "GET" and len(parts) == 2
                    or method == "POST" and len(parts) == 3 and parts[2] in {"cancel", "retry"})
        if not top and not job_route:
            return None
        token = workspace_token(request)
        owner = sha256(token)
        project = field(request.headers.get("x-research-project", ""), 512)
        if top:
            if path == "status":
                return JSONResponse(await self.status())
            if method == "POST" and not self.base:
                raise APIError(503, "Set up and start the private scientific service to process files or build reports.")
            await self.confirm_project(request, token, project)
            if path == "jobs":
                rows = await self.store.list(owner, project)
                return JSONResponse({"jobs": [serial_job(row) for row in rows]})
            body = await request_json(request, 16_384)
            if not isinstance(body, dict):
                raise APIError(400, "Send a valid scientific request.")
            row = await self.prepare_job(owner, project, path, body)
            saved, reused = await self.runner.submit(row)
            return JSONResponse({**serial_job(saved), "reused": reused}, 200 if reused else 202)
        job_id = original[1]
        if method == "GET":
            return JSONResponse(serial_job(await self.runner.owned(owner, job_id), True))
        if parts[2] == "cancel":
            return JSONResponse(serial_job(await self.runner.cancel(owner, job_id)))
        body = await request_json(request)
        return JSONResponse(serial_job(await self.runner.retry(owner, job_id, isinstance(body, dict) and body.get("shareWithAi") is True)))

    async def prepare_job(self, owner, project, kind, body):
        if kind == "molecules":
            smiles, cid, query = (field(body.get(key, ""), size) for key, size in (("smiles", 1200), ("cid", 16), ("query", 300)))
            if (not cid and not smiles) or (cid and (smiles or not query or not re.fullmatch(r"[1-9][0-9]{0,11}", cid))):
                raise APIError(400, "Supply one SMILES string or select an exact PubChem search result.")
            label = field(body.get("label", ""), 160, "PubChem CID " + cid if cid else "Molecular calculation")
            return new_job(owner, project, "molecule", label, {"smiles": smiles, "label": label, "cid": cid, "query": query}, [smiles, cid, query])
        docs = get_ids(body.get("documentIds"), 4, True)
        molecules = get_ids(body.get("moleculeIds") if body.get("moleculeIds") is not None else [], 3)
        mode = body.get("aiMode") if body.get("aiMode") is not None else "off"
        if mode not in ("off", "text", "text-and-figures"):
            raise APIError(400, "Choose a valid report extraction mode.")
        if mode != "off" and body.get("shareWithAi") is not True:
            raise APIError(403, "Authorize which source content this job may share with the external AI provider.")
        if mode != "off" and not self.ai_enabled:
            raise APIError(503, "AI extraction is unavailable. Build a local report or configure ScrapeTx AI.")
        await asyncio.gather(report_inputs(self.store, owner, project, docs, "document"), report_inputs(self.store, owner, project, molecules, "molecule"))
        title = field(body.get("title", ""), 200, "Scientific report")
        signature = extraction_signature(self.ai) if mode != "off" else ""
        consent = {"provider": "google", "scope": mode, "at": utc_now()} if mode != "off" else None
        inputs = {"documentIds": docs, "moleculeIds": molecules, "aiMode": mode, "aiSignature": signature, "consent": consent}
        return new_job(owner, project, "report", title, inputs, [docs, molecules, mode, signature])

    async def submit_prepared(self, request):
        private_credential(request, self.key)
        data = await request_json(request, 12 * 1024 * 1024)
        try:
            packet = PreparedJob.model_validate(data["row"] if isinstance(data, dict) and "row" in data else None)
        except ValidationError as exc:
            raise APIError(400, "Invalid private scientific job request.") from exc
        files = data.get("files")
        if (packet.kind not in DELEGATED_KINDS or (packet.kind == "document") != (files is not None)
                or (packet.kind == "document") == bool(packet.parent_id) or packet.kind != "document" and packet.input_bytes):
            raise APIError(400, "Invalid private scientific job request.")
        if not self.base:
            raise APIError(503, "Set up and start the private scientific service to process files or build reports.")
        row, reused = await self.runner.submit(packet.model_dump(), files)
        return {"row": row, "reused": reused}

    async def store_usage(self, request):
        private_credential(request, self.key)
        data = await request_json(request, 4096)
        owner = data.get("owner") if isinstance(data, dict) else None
        job_id = data.get("id") if isinstance(data, dict) else None
        if (not isinstance(owner, str) or not JOB_ID.fullmatch(owner) or not isinstance(job_id, str) or not JOB_ID.fullmatch(job_id)
                or type(data.get("attempt")) is not int or not 1 <= data["attempt"] <= 3 or not isinstance(data.get("receipt"), dict)):
            raise APIError(400, "Invalid private scientific usage request.")
        await self.runner.usage(owner, job_id, data["attempt"], data["receipt"])
        return {"ok": True}
