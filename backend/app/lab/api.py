import asyncio
import secrets
from urllib.parse import quote

import httpx
from starlette.responses import JSONResponse, Response

from ..core import APIError, TOKEN, compact_json, request_json, sha256, utc_now, while_connected, workspace_token
from ..jobs import JOB_ID
from ..knowledge_graph.exports import graph_csv
from ..knowledge_graph.query import REVIEWS
from ..workspace import is_project
from .assistant import checklist, interpret
from .model import (
    ALLOWED, ASSOCIATIONS, FIELDS, LABELS, PROJECT_ID, RELATED, empty_data, identifier, integer,
    invalid, object_fields, prepare_changes, sequence, short, transition,
)
from .outputs import EXPORT_BYTES, LAB_KINDS, PREDICATES, bundle, export_graph, load_history, markdown, project_graph, report_analyses
from .references import LabReferences
from .storage import LabStore, serialize_entry

BODY_LIMIT = 104_000
OP_FIELDS = {
    "edit": {"data", "title"}, "observe": {"observation"}, "correct": {"observation"},
    "review": {"decision", "note"}, "start": set(), "complete": set(), "submit_design": set(),
    "submit": set(), "reopen": set(), "archive": set(),
}


def public_actor(actor):
    return {key: actor[key] for key in ("id", "label", "role")}


async def body(request, fields, limit=BODY_LIMIT):
    return object_fields(await request_json(request, limit), fields)


def version_number(value):
    if not isinstance(value, str) or not value.isascii() or not value.isdecimal() or len(value) > 2:
        raise invalid("Choose a valid revision number.")
    return integer(int(value), "Revision")


def response_file(value, content_type, name):
    return Response(value, media_type=content_type, headers={
        "Content-Disposition": f'attachment; filename="{name}"',
    })


class LabAPI:
    def __init__(self, science, statistics):
        self.science, self.statistics = science, statistics.store
        self.store = LabStore(science.runner.directory, science.store.rest)
        self.exports = asyncio.Semaphore(2)

    async def actor(self, request, owner, *, optional=False):
        header = request.headers.getlist("x-lab-token")
        if not header and optional:
            return None
        if len(header) != 1 or not TOKEN.fullmatch(header[0]):
            raise APIError(401, "Enter an issued laboratory access key.")
        actor = await self.store.actor(owner, sha256(header[0]))
        if not actor:
            raise APIError(401, "This laboratory access key is unavailable in the workspace.")
        return actor

    async def identity(self, request, owner, path, method):
        if path == ["identity"] and method == "GET":
            actor = await self.actor(request, owner, optional=True)
            return JSONResponse({"initialized": bool(actor) or await self.store.initialized(owner),
                                 "actor": public_actor(actor) if actor else None})
        if path == ["identity", "bootstrap"] and method == "POST":
            supplied = await body(request, {"label"}, 768)
            return await self.issue(owner, None, supplied.get("label"), "owner", "bootstrap")
        actor = await self.actor(request, owner)
        if actor["role"] != "owner":
            raise APIError(403, "Only the laboratory owner can manage access keys.")
        if path == ["identities"] and method == "GET":
            return JSONResponse({"members": await self.store.members(owner)})
        if path == ["identities"] and method == "POST":
            supplied = await body(request, {"label", "role"}, 768)
            role = supplied.get("role")
            if role not in ("researcher", "reviewer"):
                raise invalid("Choose a researcher or reviewer role.")
            return await self.issue(owner, actor["id"], supplied.get("label"), role, "issue")
        if len(path) == 2 and path[0] == "identities" and method == "DELETE":
            await self.store.member_change(owner, actor["id"], "revoke", {"id": identifier(path[1]), "at": utc_now()})
            return JSONResponse({"revoked": True})
        raise APIError(404, "Laboratory endpoint not found.")

    async def issue(self, owner, issuer, label, role, operation):
        key = secrets.token_hex(32)
        member = {"id": secrets.token_hex(16), "label": short(label, "Display name", 100, required=True),
                  "role": role, "secret_hash": sha256(key), "at": utc_now()}
        await self.store.member_change(owner, issuer, operation, member)
        return JSONResponse({"actor": public_actor(member), "key": key}, status_code=201)

    async def dispatch(self, request, path):
        token = workspace_token(request)
        owner = sha256(token)
        method = "GET" if request.method == "HEAD" else request.method
        parts = path.split("/")
        if parts[0] in {"identity", "identities"}:
            return await self.identity(request, owner, parts, method)
        if len(parts) < 2 or parts[0] != "projects":
            raise APIError(404, "Laboratory endpoint not found.")
        project, *tail = parts[1:]
        identifier(project, PROJECT_ID)
        header = request.headers.getlist("x-research-project")
        if header != [project]:
            raise APIError(404, "Open the selected research project before using its laboratory.")
        actor = await self.actor(request, owner)
        workspace = request.app.state.workspaces
        project_record = await workspace.get(token, "projects", project)
        if not is_project(project_record):
            raise APIError(404, "Choose a project in your workspace.")
        context = LabReferences(self.science, self.statistics, workspace, self.store, token, owner, project, project_record)
        if not tail and method == "GET":
            data = await context.context()
            return JSONResponse({"project": {"id": project, "title": project_record.get("title"), "objective": project_record.get("question")},
                                 "actor": public_actor(actor), **data, "kinds": LABELS, "fields": FIELDS,
                                 "relations": {kind: sorted(options) for kind, options in RELATED.items()}})
        if len(tail) == 2 and tail[0] == "sources" and method == "GET":
            records = await context.candidates(tail[1], request.query_params.get("parent", ""))
            return JSONResponse({"sources": records})
        if tail == ["compare"] and method == "POST":
            return await self.compare(context, request)
        if tail == ["graph"] and method == "GET":
            return await self.graph(context, request)
        if tail == ["records"] and method == "POST":
            return await self.create(context, request, public_actor(actor))
        if len(tail) >= 2 and tail[0] == "records":
            return await self.record(context, request, public_actor(actor), method, identifier(tail[1]), tail[2:])
        raise APIError(404, "Laboratory endpoint not found.")

    async def resolved(self, context, kind, record_id, patch, previous):
        patch = object_fields(patch, ALLOWED)
        result = {}
        if "links" in patch:
            result["links"] = await context.resolve_links(patch["links"], previous["links"])
        if "related" in patch:
            result["related"] = await context.related(patch["related"], RELATED[kind], record_id)
        if "protocol" in patch:
            if kind != "experiment":
                raise invalid("Only experiment records can pin a protocol.")
            criteria = patch["protocol"]
            link = (await context.related([criteria], {"protocol"}, record_id))[0] if criteria is not None else None
            if link:
                version = await self.store.version(context.owner, context.project, link["id"], link["revision"])
                if version["status"] != "completed" or version["entry"]["data"].get("review", {}).get("decision") != "approve":
                    raise invalid("Choose an independently reviewed protocol version.")
            result["protocol"] = link
        return result

    async def version(self, context, record_id, revision):
        version = await self.store.version(context.owner, context.project, record_id, revision)
        if not version:
            raise APIError(404, "This revision is unavailable in the selected project.")
        return version

    async def head(self, context, record_id):
        head = await self.store.head(context.owner, context.project, record_id)
        if not head:
            raise APIError(404, "This record is unavailable in the selected project.")
        return head

    @staticmethod
    def command_digest(command, actor):
        try:
            return sha256(serialize_entry({"command": command, "actor": actor["id"]}))
        except (ValueError, RecursionError, UnicodeError) as exc:
            raise invalid("The record contains an invalid value.") from exc

    @staticmethod
    def make_entry(context, identity, kind, revision, previous, actor, at, action, title, status, data, command_digest, details):
        return {"schemaVersion": 1, "projectId": context.project, "recordId": identity, "kind": kind,
                "revision": revision, "previousDigest": previous, "title": title, "status": status,
                "actor": actor, "recordedAt": at, "action": action, "data": data,
                "requestDigest": command_digest, "details": details}

    async def existing_result(self, context, identity, revision, command_digest):
        previous = await self.store.version(context.owner, context.project, identity, revision)
        if previous and previous["entry"]["requestDigest"] == command_digest:
            return JSONResponse({"record": await self.head(context, identity), "version": previous, "reused": True})
        raise APIError(409, "This record has a newer revision. Reopen it before saving.")

    async def commit(self, context, record_id, kind, revision, previous, entry):
        try:
            saved = await self.store.commit(context.owner, context.project, record_id, kind, revision, previous, entry)
        except APIError as exc:
            if exc.status != 409:
                raise
            return await self.existing_result(context, record_id, revision + 1, entry["requestDigest"])
        return JSONResponse({"record": await self.head(context, record_id), "version": saved, "reused": False}, 201)

    async def create(self, context, request, actor):
        if actor["role"] not in {"owner", "researcher"}:
            raise APIError(403, "Choose a researcher access key to create a record.")
        supplied = await body(request, {"id", "kind", "title", "data"})
        record_id, kind = identifier(supplied.get("id")), supplied.get("kind")
        if not isinstance(kind, str) or kind not in LABELS:
            raise invalid("Choose a supported laboratory record type.")
        request_digest = self.command_digest(supplied, actor)
        if await self.store.head(context.owner, context.project, record_id):
            return await self.existing_result(context, record_id, 1, request_digest)
        title = short(supplied.get("title"), "Title", 160, required=True)
        initial, patch = empty_data(), object_fields(supplied.get("data", {}), ALLOWED)
        resolved = await self.resolved(context, kind, record_id, patch, initial)
        data = prepare_changes(kind, initial, patch, resolved)
        at = utc_now()
        entry = self.make_entry(context, record_id, kind, 1, None, actor, at, "create", title, "draft", data, request_digest, {})
        return await self.commit(context, record_id, kind, 0, None, entry)

    async def record(self, context, request, actor, method, identity, tail):
        head = await self.head(context, identity)
        if tail == ["revisions"] and method == "GET":
            return JSONResponse({"revisions": await self.store.revisions(context.owner, context.project, identity)})
        if len(tail) == 2 and tail[0] == "revisions" and method == "GET":
            return JSONResponse({"record": head, "version": await self.version(context, identity, version_number(tail[1]))})
        if not tail and method == "GET":
            return JSONResponse({"record": head, "version": await self.version(context, identity, head["revision"])})
        if not tail and method == "PATCH":
            return await self.change(context, request, actor, head)
        if tail == ["assistant"] and method == "POST":
            supplied = await body(request, {"revision", "analysisKey", "shareWithAi"}, 1024)
            version = await self.version(context, identity, integer(supplied.get("revision"), "Revision"))
            version["kind"] = head["kind"]
            if "analysisKey" in supplied:
                result = await while_connected(request, interpret(context, version, identifier(supplied["analysisKey"], JOB_ID),
                                                                  supplied.get("shareWithAi")))
                return JSONResponse(result)
            return JSONResponse({"revision": version["revision"], **checklist(version)})
        if len(tail) == 2 and tail[0] == "exports" and method == "GET":
            revision = request.query_params.get("revision")
            return await self.export(context, request, head, version_number(revision) if revision else head["revision"], tail[1])
        raise APIError(404, "Laboratory endpoint not found.")

    async def change(self, context, request, actor, head):
        supplied = await body(request, {"expectedRevision", "action", "data", "title", "note", "decision", "observation"})
        expected = integer(supplied.get("expectedRevision"), "Expected revision")
        operation = supplied.get("action")
        if not isinstance(operation, str) or operation not in OP_FIELDS:
            raise invalid("Choose a laboratory record action.")
        object_fields(supplied, OP_FIELDS[operation] | {"expectedRevision", "action"})
        request_digest = self.command_digest(supplied, actor)
        identity, kind = head["id"], head["kind"]
        if expected != head["revision"]:
            return await self.existing_result(context, identity, expected + 1, request_digest)
        if operation == "review" and actor["role"] not in {"owner", "reviewer"} or operation != "review" and not (
            actor["role"] == "owner" or actor["role"] == "researcher" and head["author_id"] == actor["id"]
        ):
            raise APIError(403, "Your laboratory role cannot change this record.")
        previous = await self.version(context, identity, expected)
        data = previous["entry"]["data"]
        patch = object_fields(supplied.get("data", {}), ALLOWED)
        resolved = await self.resolved(context, kind, identity, patch, data) if patch.keys() & ASSOCIATIONS else {}
        at = utc_now()
        title, status, revised, details = transition(head, previous["entry"], supplied, actor, at, resolved)
        entry = self.make_entry(context, identity, kind, expected + 1, previous["digest"], actor, at,
                                operation, title, status, revised, request_digest, details)
        return await self.commit(context, identity, kind, expected, previous["digest"], entry)

    async def compare(self, context, request):
        supplied = await body(request, {"formulations"}, 1800)
        versions = await context.related(sequence(supplied.get("formulations"), 6, "A formulation comparison"), {"formulation"}, None)
        if len(versions) < 2:
            raise invalid("Choose at least two formulation versions.")
        rows = []
        for entry in versions:
            value = (await self.version(context, entry["id"], entry["revision"]))["entry"]["data"]
            rows.append({**entry, "formulation": value["composition"], "calculation": value["calculation"]})
        return JSONResponse({"formulations": rows, "basis": "Mass and mass percentage with original ingredient identities."})

    async def graph(self, context, request):
        params = request.query_params
        q, kind, review, predicate, root = (params.get(param, "") for param in ("q", "kind", "review", "predicate", "root"))
        page, depth = params.get("page", "0"), params.get("depth", "1")
        if (len(q) > 160 or kind and kind not in LAB_KINDS or review and review not in REVIEWS or predicate and predicate not in PREDICATES
                or not page.isascii() or not page.isdecimal() or len(page) > 2 or depth not in {"1", "2", "3"}):
            raise invalid("Choose valid laboratory graph filters.")
        if root:
            identifier(root, JOB_ID)
        rows = await self.store.current_versions(context.owner, context.project)
        title = context.project_data.get("title")
        digest = sha256(compact_json([context.project, title, sorted(row["digest"] for row in rows)]))
        if expected := params.get("version"):
            if expected != digest:
                raise APIError(409, "The laboratory graph changed. Refresh it before opening the relationship.")
        view, project_node, omitted = await asyncio.to_thread(project_graph, context.project, title, rows)
        if selected_edge := params.get("edge"):
            edge = view.edge(identifier(selected_edge, JOB_ID))
            return JSONResponse({"relationship": edge, "evidence": view.evidence[selected_edge]})
        if fmt := params.get("format"):
            if fmt not in {"json", "csv"}:
                raise invalid("Choose a JSON or CSV graph export.")
            output = export_graph(view, context.project, digest, omitted)
            value, media = (compact_json(output), "application/json") if fmt == "json" else (graph_csv(output).encode(), "text/csv")
            if len(value) > EXPORT_BYTES:
                raise APIError(413, "The laboratory graph is too large to export in one file.")
            return response_file(value, media, f"laboratory-graph.{fmt}")
        selection = view.explore({"q": q, "kind": kind, "review": review, "predicate": predicate,
                                  "root": root or (project_node if not q and not kind else ""),
                                  "page": int(page), "depth": int(depth)})
        selection["nodes"] = [view.entity(node["id"], detail=True) for node in selection["nodes"]]
        return JSONResponse({"version": digest, **selection, "omitted": omitted})

    async def export(self, context, request, head, revision, format_):
        if format_ not in {"md", "zip", "docx"}:
            raise invalid("Choose Markdown, DOCX or a reproducibility ZIP.")
        if self.exports.locked():
            raise APIError(429, "Laboratory exports are busy. Try again shortly.")

        async def build():
            async with self.exports:
                history = await load_history(context, head, await self.version(context, head["id"], revision))
                analyses = await report_analyses(context, history)
                name = f'laboratory-{head["id"][:10]}-v{revision}'
                if format_ == "zip":
                    return response_file(await bundle(context, history, analyses), "application/zip", name + ".zip")
                content = markdown(history, analyses)
                if format_ == "md":
                    value = f'# {history[0]["title"]}\n\n{content}'
                    return response_file(value, "text/markdown", name + ".md")
                return await self.docx(history[0]["title"], content, name)

        return await while_connected(request, build())

    async def docx(self, title, content, name):
        if not self.science.legacy:
            raise APIError(503, "Start the private Office export service, or choose Markdown or ZIP.")
        try:
            async with self.science.private.stream(
                "POST", self.science.legacy + "/api/export/document",
                headers={"X-Scrapetx-Internal": self.science.key},
                json={"title": title, "content": content, "format": "docx"},
                timeout=httpx.Timeout(30, connect=3), follow_redirects=False,
            ) as result:
                if not result.is_success:
                    raise APIError(502, "The private DOCX export could not complete. Markdown and ZIP are available.")
                chunks = bytearray()
                async for chunk in result.aiter_bytes():
                    if len(chunks) + len(chunk) > EXPORT_BYTES:
                        raise APIError(502, "The DOCX export exceeded its file limit.")
                    chunks.extend(chunk)
        except httpx.RequestError as exc:
            raise APIError(503, "The private Office export service is unavailable.") from exc
        if not chunks.startswith(b"PK"):
            raise APIError(502, "The Office export did not return a valid document.")
        return response_file(bytes(chunks), "application/vnd.openxmlformats-officedocument.wordprocessingml.document", name + ".docx")
