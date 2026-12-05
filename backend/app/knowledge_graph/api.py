import secrets

from starlette.responses import JSONResponse, Response

from ..core import APIError, request_json, sha256, utc_now, while_connected, workspace_token
from ..jobs import JOB_ID, serial_job
from .exports import graph_csv, graph_export
from .model import clean
from .query import GraphView, filters
from .research import research


async def object_body(request, keys, limit=4096):
    body = await request_json(request, limit)
    if not isinstance(body, dict) or set(body) - keys:
        raise APIError(422, "Supply the requested graph fields.")
    return body


def identity(value):
    if not isinstance(value, str) or not JOB_ID.fullmatch(value):
        raise APIError(404, "This graph record is unavailable.")
    return value


class GraphAPI:
    def __init__(self, service):
        self.service = service
        self.store = service.store

    async def report(self, request, token, report_id):
        identity(report_id)
        owner = sha256(token)
        record = await self.service.jobs.get(owner, report_id)
        project = request.headers.get("x-research-project", "")
        if (not record or record["kind"] != "report" or record["status"] != "completed"
                or project and project != record["project_id"]):
            raise APIError(404, "This completed report is unavailable in your project.")
        await self.service.science.confirm_project(request, token, record["project_id"])
        return record

    async def version(self, report, version_id):
        data = await self.store.version(report["workspace_hash"], identity(version_id))
        if not data or data["deleted"] or data["report_id"] != report["id"] or data["project_id"] != report["project_id"]:
            raise APIError(404, "This knowledge graph version is unavailable in the report.")
        return data

    async def dispatch(self, request, path):
        report_id, *parts = path.split("/")
        token = workspace_token(request)
        report = await self.report(request, token, report_id)
        owner = report["workspace_hash"]
        method = "GET" if request.method == "HEAD" else request.method
        if not parts and method == "GET":
            versions = await self.store.versions(owner, report_id)
            jobs = await self.service.jobs.children(owner, report_id, "knowledge-graph")
            return JSONResponse({"versions": versions, "jobs": [serial_job(row) for row in jobs if row["status"] != "completed"]})
        if parts == ["versions"] and method == "POST":
            body = await object_body(request, {"aiMode", "shareWithAi"}, 900)
            mode = body.get("aiMode", "off")
            if mode not in ("off", "text"):
                raise APIError(422, "Choose local processing or optional excerpt interpretation.")
            if mode == "text" and body.get("shareWithAi") is not True:
                raise APIError(403, "Authorize sharing selected excerpts with ScrapeTx AI.")
            job, reused = await self.service.submit(report, mode == "text")
            return JSONResponse({**serial_job(job), "reused": reused}, 200 if reused else 202)
        if len(parts) < 2 or parts[0] != "versions":
            raise APIError(404, "Knowledge Graph endpoint not found.")
        version = await self.version(report, parts[1])
        version_id, tail = version["id"], parts[2:]
        if not tail and method == "DELETE":
            if not await self.store.remove(owner, version_id):
                raise APIError(404, "This graph was already removed.")
            return JSONResponse({"deleted": True})
        if tail and tail[0] == "snapshots":
            return await self.snapshot_route(request, report, version, tail[1:], method)
        graph = GraphView(await self.store.graph(owner, version_id))
        if not tail and method == "GET":
            return JSONResponse({"meta": version["meta"], **graph.explore(filters(request.query_params))})
        if len(tail) == 2 and tail[0] == "entities" and method == "GET":
            return JSONResponse(graph.entity(identity(tail[1]), detail=True))
        if tail and tail[0] == "edges" and len(tail) >= 2:
            return await self.edge_route(request, owner, version_id, graph, tail[1:], method)
        if tail == ["export"] and method == "GET":
            return await self.export(request, owner, version, graph)
        if tail == ["research"] and method == "POST":
            values = await object_body(request, {"q", "root", "kind", "predicate", "depth", "includeMemory"})
            selected = filters(values)
            if selected["root"]:
                identity(selected["root"])
            result = await while_connected(request, research(
                request, self.service, report, graph, token, selected, values.get("includeMemory") is True,
            ))
            return JSONResponse(result)
        raise APIError(404, "Knowledge Graph endpoint not found.")

    async def edge_route(self, request, owner, version, graph, tail, method):
        edge = graph.edge(identity(tail[0]))
        if len(tail) == 1 and method == "GET":
            evidence, reviews = await self.store.evidence(owner, version, edge["id"])
            return JSONResponse({"edge": edge, "subject": graph.entity(edge["subject"]), "object": graph.entity(edge["object"]),
                                 "evidence": evidence, "reviews": reviews})
        if tail[1:] == ["reviews"] and method == "POST":
            values = await object_body(request, {"revision", "decision", "note"}, 4800)
            revision, decision, note = values.get("revision"), values.get("decision"), values.get("note")
            if (type(revision) is not int or not 0 <= revision < 12 or decision not in ("verified", "rejected", "pending")
                    or not isinstance(note, str) or not 1 <= len(note) <= 500 or not clean(note, 500)):
                raise APIError(422, "Choose a review decision and enter a reason or correction note.")
            if decision == "verified" and not any(row["source"].get("sourceId") for row in graph.evidence[edge["id"]]):
                raise APIError(422, "A verified relationship needs a source record.")
            if not await self.store.review(owner, version, edge["id"], revision, decision, clean(note, 500)):
                raise APIError(409, "This relationship changed. Reopen it before recording a review.")
            return JSONResponse({"revision": revision + 1, "decision": decision}, 201)
        raise APIError(404, "Knowledge Graph endpoint not found.")

    async def snapshot_route(self, request, report, version, tail, method):
        owner, version_id = report["workspace_hash"], version["id"]
        if not tail and method == "GET":
            return JSONResponse({"snapshots": await self.store.snapshots(owner, version_id)})
        if not tail and method == "POST":
            body = await object_body(request, {"label", "shared", "q", "kind", "root", "predicate", "review", "depth"})
            label, shared = clean(body.get("label"), 100), body.get("shared") is True
            if not label:
                raise APIError(422, "Enter a snapshot name.")
            view = GraphView(await self.store.graph(owner, version_id, fresh=True))
            selected = view.explore(filters(body))
            if not selected["root"]:
                raise APIError(422, "Select a graph entity before saving a snapshot.")
            edges = [edge["id"] for edge in selected["edges"]]
            memory = view.memory_edges(edges) if shared else set()
            if shared and (not memory or not report["project_id"]):
                raise APIError(422, "Workspace reuse requires a project and at least one verified, unopposed relationship.")
            data = {"root": selected["root"], "nodes": [row["id"] for row in selected["nodes"]], "edges": edges,
                    "decisions": {edge["id"]: {"review": edge["review"], "revision": edge["revision"]}
                                  for edge in selected["edges"]}, "memoryEdges": sorted(memory)}
            entry = {"id": secrets.token_hex(32), "created_at": utc_now(), "label": label, "shared": shared, "data": data}
            await self.store.save_snapshot(owner, version_id, entry)
            return JSONResponse(entry, 201)
        if len(tail) == 1:
            key = identity(tail[0])
            if method == "GET":
                [entry] = await self.snapshot(owner, version_id, key)
                view = GraphView(await self.store.graph(owner, version_id))
                data = entry["data"]
                nodes = [view.entity(entity) for entity in data["nodes"]]
                edges = [{**view.edges[edge], **data["decisions"][edge]} for edge in data["edges"]]
                return JSONResponse({"id": key, "label": entry["label"], "shared": entry["shared"], "root": data["root"],
                                     "nodes": nodes, "edges": edges})
            if method == "DELETE" and await self.store.delete_snapshot(owner, version_id, key):
                return JSONResponse({"deleted": True})
        raise APIError(404, "This snapshot is unavailable.")

    async def snapshot(self, owner, version, key):
        entries = await self.store.snapshots(owner, version, identity=identity(key))
        if not entries:
            raise APIError(404, "This graph snapshot is unavailable.")
        return entries

    async def export(self, request, owner, version, graph):
        kind = request.query_params.get("format", "json")
        if kind not in ("json", "csv"):
            raise APIError(422, "Choose a JSON or CSV graph export.")
        key = request.query_params.get("snapshot", "")
        entries = await self.snapshot(owner, version["id"], key) if key else []
        data = graph_export(graph, version["meta"], version["id"], entries[0]["data"] if entries else None)
        headers = {"Content-Disposition": f'attachment; filename="scrapetx-graph-{version["id"][:10]}.{kind}"'}
        if kind == "csv":
            return Response(graph_csv(data), media_type="text/csv", headers=headers)
        return JSONResponse(data, headers=headers)
