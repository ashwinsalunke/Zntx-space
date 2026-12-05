import json
import math
import re
from contextlib import asynccontextmanager

from starlette.responses import JSONResponse, Response

from .core import APIError, request_json, sha256, while_connected, workspace_token
from .jobs import JOB_ID
from .statistics_datasets import MAX_BYTES, report_dataset, uploaded_dataset
from .statistics_exports import export_statistics
from .statistics_interpretation import interpret_result
from .statistics_store import StatisticsStore

BODY_LIMIT = 710_000
PREVIEW_ROWS = 12
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")


def summary(row):
    return {"id": row["id"], "createdAt": row["created_at"], "archived": row["archived"], **row["meta"]}


async def object_body(request, limit):
    body = await request_json(request, limit)
    if not isinstance(body, dict):
        raise APIError(400, "Send a JSON object.")
    return body


class StatisticsAPI:
    def __init__(self, science):
        self.science = science
        self.store = StatisticsStore(science.runner.directory, science.store.rest)
        self.active = set()

    @asynccontextmanager
    async def reserve(self, owner):
        if owner in self.active or len(self.active) >= 2:
            raise APIError(429, "Statistics processing is busy. Let the current analysis finish.")
        self.active.add(owner)
        try:
            yield
        finally:
            self.active.remove(owner)

    async def report(self, request, identity):
        token = workspace_token(request)
        owner = sha256(token)
        if not JOB_ID.fullmatch(identity):
            raise APIError(404, "This scientific report is unavailable.")
        report = await self.science.store.get(owner, identity)
        project = request.headers.get("x-research-project")
        if (not report or report["kind"] != "report" or report["status"] != "completed"
                or project and project != report["project_id"]):
            raise APIError(404, "This completed scientific report is unavailable in your project.")
        await self.science.confirm_project(request, token, report["project_id"])
        return owner, report

    async def record(self, owner, report, kind, identity):
        if not JOB_ID.fullmatch(identity):
            raise APIError(404, "This statistics record is unavailable in the report.")
        record = await self.store.get(owner, report, kind, identity)
        if not record:
            raise APIError(404, "This statistics record is unavailable in the report.")
        return record

    async def dispatch(self, request, path):
        report_id, *parts = path.split("/")
        method = "GET" if request.method == "HEAD" else request.method
        owner, report = await self.report(request, report_id)
        if not parts and method == "GET":
            return JSONResponse({"datasets": [summary(row) for row in await self.store.list(owner, report_id, "dataset")],
                                 "analyses": [summary(row) for row in await self.store.list(owner, report_id, "analysis")],
                                 "maxFileBytes": MAX_BYTES})
        if parts == ["datasets"] and method == "POST":
            data = await object_body(request, BODY_LIMIT)
            identity, meta, payload = await self.prepare_dataset(owner, report, data)
            record, reused = await self.store.create(owner, report_id, "dataset", identity, meta, payload)
            return JSONResponse({**summary(record), "reused": reused}, 200 if reused else 201)
        if parts and parts[0] == "datasets" and len(parts) >= 2:
            return await self.dataset_route(request, owner, report_id, method, parts[1], parts[2:])
        if parts == ["analyses"] and method == "POST":
            data = await object_body(request, 16_384)
            return await while_connected(request, self.analyze(owner, report_id, data))
        if parts and parts[0] == "analyses" and len(parts) >= 2:
            return await self.analysis_route(request, owner, report_id, method, parts[1], parts[2:])
        raise APIError(404, "Statistics endpoint not found.")

    async def analyze(self, owner, report, data):
        result = await self.compute(owner, report, data)
        return JSONResponse(result, 200 if result["reused"] else 201)

    async def compute(self, owner, report, data):
        if set(data) != {"datasetId", "spec"} or not isinstance(data["datasetId"], str) or not isinstance(data["spec"], dict):
            raise APIError(422, "Choose a dataset and a statistical analysis.")
        dataset = await self.record(owner, report, "dataset", data["datasetId"])
        if dataset["archived"]:
            raise APIError(409, "Restore this dataset before running a new analysis.")
        async with self.reserve(owner):
            health = await self.science.processor("health")
            version = health.get("statistics")
            if not isinstance(version, str) or not VERSION.fullmatch(version):
                raise APIError(503, "Install the statistics requirements in the private scientific service.")
            try:
                identity = sha256(json.dumps([version, dataset["id"], data["spec"]], sort_keys=True, allow_nan=False))
            except (ValueError, RecursionError) as exc:
                raise APIError(422, "The analysis specification contains an invalid number or field.") from exc
            if found := await self.store.get(owner, report, "analysis", identity):
                return {**summary(found), "result": found["payload"]["result"], "reused": True}
            await self.store.check_quota(owner, report, "analysis")
            computation = await self.science.processor("statistics", {
                "headers": dataset["meta"]["headers"], "rows": dataset["payload"]["rows"],
                "sourceKind": dataset["meta"]["source"]["kind"], "spec": data["spec"],
            })
            verify_result(computation, version, dataset["meta"]["rowCount"], data["spec"].get("method"))
            meta = {"datasetId": dataset["id"], "method": computation["spec"]["method"], "label": computation["label"]}
            saved, reused = await self.store.create(owner, report, "analysis", identity, meta, {"result": computation})
            return {**summary(saved), "result": saved["payload"]["result"], "reused": reused}

    async def analysis_route(self, request, owner, report, method, identity, tail):
        record = await self.record(owner, report, "analysis", identity)
        if method == "GET" and not tail:
            return JSONResponse({**summary(record), **record["payload"]})
        if method == "GET" and tail == ["export"]:
            source = await self.record(owner, report, "dataset", record["meta"]["datasetId"])
            content = export_statistics(report, record, source)
            return Response(content, media_type="application/zip", headers={
                "Content-Disposition": f'attachment; filename="scrapetx-statistics-{identity[:12]}.zip"',
            })
        if method == "POST" and tail == ["interpret"]:
            body = await object_body(request, 1024)
            if body != {"shareWithAi": True} or body["shareWithAi"] is not True:
                raise APIError(403, "Confirm permission to share these aggregate results with ScrapeTx AI.")
            return await while_connected(request, self.interpret(owner, report, record))
        raise APIError(404, "Statistics endpoint not found.")

    async def interpret(self, owner, report, record):
        async with self.reserve(owner):
            saved = await self.record(owner, report, "analysis", record["id"])
            if prior := saved["payload"].get("interpretation"):
                return JSONResponse(prior)
            interpretation = await interpret_result(self.science.ai, saved["payload"]["result"])
            await self.store.save_interpretation(owner, report, saved, interpretation)
            return JSONResponse(interpretation)

    async def prepare_dataset(self, owner, report, data):
        if data.get("source") == "upload":
            return uploaded_dataset(data)
        if data.get("source") != "document":
            raise APIError(422, "Choose an uploaded dataset or a source document from this report.")
        identity = data.get("documentId")
        if not isinstance(identity, str) or identity not in report["result"].get("documentIds", []):
            raise APIError(404, "Choose a source document attached to this report.")
        document = await self.science.store.get(owner, identity)
        if (not document or document["kind"] != "document" or document["status"] != "completed"
                or document["project_id"] != report["project_id"]):
            raise APIError(404, "This source document is unavailable in the report.")
        return report_dataset(document)

    async def dataset_route(self, request, owner, report, method, identity, tail):
        record = await self.record(owner, report, "dataset", identity)
        if not tail and method == "PATCH":
            data = await object_body(request, 1024)
            if set(data) != {"archived"} or type(data["archived"]) is not bool:
                raise APIError(422, "Choose whether to archive or restore this dataset.")
            return JSONResponse(summary(await self.store.archive(owner, report, identity, data["archived"])))
        payload = record["payload"]
        if not tail and method == "GET":
            return JSONResponse({**summary(record), "preview": payload["rows"][:PREVIEW_ROWS]})
        if method == "GET" and len(tail) == 2 and tail[0] == "rows":
            value = tail[1]
            if not value.isascii() or not value.isdecimal() or len(value) > 5 or int(value) >= len(payload["rows"]):
                raise APIError(404, "This dataset row is unavailable.")
            index = int(value)
            return JSONResponse({"index": index, "cells": dict(zip(record["meta"]["headers"], payload["rows"][index])),
                                 "locator": payload["locators"][index], "source": record["meta"]["source"]})
        raise APIError(404, "Statistics endpoint not found.")


def verify_result(result, version, count, method):
    invalid = "The scientific processor returned invalid statistical evidence."

    def number(value):
        return type(value) in (int, float) and math.isfinite(value)

    def index(value):
        return type(value) is int and 0 <= value < count

    def indexes(values):
        return isinstance(values, list) and all(index(value) for value in values)

    metrics = result.get("metrics")
    audit = result.get("preprocessing")
    spec = result.get("spec")
    chart = result.get("chart")
    if (result.get("engineVersion") != version or not isinstance(spec, dict) or spec.get("method") != method
            or not isinstance(result.get("label"), str) or not isinstance(metrics, list) or not 1 <= len(metrics) <= 128
            or not isinstance(result.get("details"), dict) or not isinstance(result.get("warnings"), list)
            or not isinstance(audit, dict) or not audit.get("usedRows") or not indexes(audit["usedRows"])
            or not indexes(audit.get("missingRows")) or not isinstance(chart, dict)
            or not isinstance(chart.get("points"), list) or chart.get("type") not in {"scatter", "forest"}):
        raise APIError(502, invalid)
    used = set(audit["usedRows"])
    seen = set()
    for item in metrics:
        if (not isinstance(item, dict) or not isinstance(item.get("id"), str) or item["id"] in seen
                or not number(item.get("value"))
                or "rows" in item and (not indexes(item["rows"]) or not set(item["rows"]) <= used)):
            raise APIError(502, invalid)
        if "interval" in item:
            interval = item["interval"]
            if (not isinstance(interval, dict) or not number(interval.get("lower"))
                    or not number(interval.get("upper")) or interval["lower"] > interval["upper"]
                    or interval.get("level") != .95):
                raise APIError(502, invalid)
        seen.add(item["id"])
    for point in chart["points"]:
        if (not isinstance(point, dict) or not number(point.get("x")) or not number(point.get("y"))
                or ("row" in point or chart["type"] == "scatter")
                and (not index(point.get("row")) or point["row"] not in used)):
            raise APIError(502, invalid)
