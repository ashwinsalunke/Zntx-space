import asyncio
import logging
import sqlite3
from contextlib import suppress
from datetime import datetime

from starlette.responses import JSONResponse

from ..core import APIError, compact_json, request_json, sha256, utc_now, while_connected, workspace_token
from ..intelligence import research_text
from ..jobs import ACTIVE, JOB_ID, JobRunner, new_job, serial_job
from ..lab.api import response_file
from ..lab.model import PROJECT_ID
from .engine import ResearchEngine, state_summary
from .evidence import publishable, text
from .plan import TOOL_LABELS, compile_plan, normalized_request
from .providers import ModelRouter
from .storage import ResearchStore, retention_cutoff

LOGGER = logging.getLogger("scrapetx.research")
BODY_LIMIT = 20_000
EXPORT_TYPES = {"json", "md", "docx"}


def request_fields(body, fields):
    if not isinstance(body, dict) or body.keys() - fields:
        raise APIError(422, "Supply the supported research session fields.")
    return body


def actor_scope(row, actor):
    return not row["scope_actor"] or row["scope_actor"] == actor


def expired(row):
    return row["status"] not in ACTIVE and datetime.fromisoformat(row["updated_at"]) < datetime.fromisoformat(retention_cutoff())


def session(row, *, detail=False):
    view = {**serial_job(row), "privateLabContext": bool(row["scope_actor"]), "revision": row.get("revision")}
    if detail:
        view.update(plan=row["input"]["plan"], approval=row["input"]["approval"],
                    checkpoint=state_summary(row.get("checkpoint")), output=row.get("result"))
    return view


def report_markdown(output):
    by_id = {row["id"]: row for row in output["evidence"]}
    sections = ["## Objective", text(output["objective"], 380), "## Evidence-backed results"]
    for item in output["statements"]:
        row = by_id[item["evidenceId"]]
        value = row["value"]
        reference = row["title"] + " · " + (row["url"] or row["sourceId"])
        if item["kind"] == "recorded-value":
            content = value["metric"] + ": " + value["original"] + (" " + value["unit"] if value["unit"] else " (unit unspecified)")
        else:
            content = ("“" + row["quote"] + "”") if row["quote"] else "Passage available at the source"
        place = row["locator"]
        address = ", ".join(str(place[key]) for key in ("fileName", "section", "page", "line", "row") if key in place)
        sections.append(f"- {content} [{reference}{' · ' + address if address else ''}]")
    if not output["statements"]:
        sections.append("The selected evidence was insufficient for a grounded result.")
    sections += ["## Scope and verification", *(f"- {item['detail']}" for item in output["verification"]["findings"])]
    sections += ["## Limitations", *("- " + item for item in output["limitations"])]
    ancillary = [row for row in output["evidence"] if row["kind"] in {"curated-record", "graph-link", "figure", "digitized-estimate"}
                 and row.get("screen", {}).get("decision") != "exclude"]
    if ancillary:
        sections += ["## Chemistry, figures and related records",
                     *("- " + row["title"] + " · " + row["kind"] + " · " + (row["url"] or row["href"] or row["sourceId"])
                       for row in ancillary)]
    if output.get("gaps"):
        sections += ["## Gaps in the available evidence", *("- " + item["detail"] for item in output["gaps"])]
    sections += ["## Proposed follow-up", *("- " + item["action"] for item in output["proposedFollowup"])]
    if output.get("humanReviews"):
        sections += ["## Human review", *(f'- {entry["decision"]} · {entry["at"]} · {entry["note"]}' for entry in output["humanReviews"])]
    sections += ["## References and reproducibility", "- Plan " + output["planId"], "- Session " + output["sessionId"]]
    if provenance := output.get("reproducibility"):
        sections.append("- Engine " + provenance["engine"] + " · " + ", ".join(step["tool"] for step in provenance["tools"]))
    for row in output["evidence"][:35]:
        ident = ", ".join(row["identifiers"]) or row["sourceId"]
        sections.append(f'- {row["title"]} · {ident} · evidence {row["id"][:14]}')
    return "\n\n".join(sections)


class ResearchAPI:
    def __init__(self, settings, client, science, statistics, lab, ranker, europe):
        self.lab = lab
        self.router = ModelRouter(science.ai, ranker)
        self.engine = ResearchEngine(science, statistics, lab.store, ranker, self.router, europe)
        self.store = ResearchStore(settings, client)
        self.runner = JobRunner(settings, self.store, self.engine.run, native=True, kind="research-session",
                                checkpointed=True, concurrency=1, beta=science.beta)
        self.age_task = None
        self.exports = asyncio.Semaphore(2)

    def start(self):
        self.runner.start()
        self.age_task = asyncio.create_task(self.prune())

    async def close(self):
        if self.age_task:
            self.age_task.cancel()
            with suppress(asyncio.CancelledError):
                await self.age_task
        await self.runner.close()

    async def prune(self):
        while True:
            try:
                await self.store.expired()
            except (APIError, sqlite3.Error, OSError):
                LOGGER.warning("research_session_retention_unavailable")
            await asyncio.sleep(3600)

    async def dispatch(self, request, path):
        project, *parts = path.split("/")
        if not PROJECT_ID.fullmatch(project) or request.headers.getlist("x-research-project") != [project]:
            raise APIError(404, "Open the selected research project before starting a session.")
        token = workspace_token(request)
        owner = sha256(token)
        await self.engine.science.confirm_project(request, token, project)
        identity = await self.lab.actor(request, owner, optional=True)
        actor = identity["id"] if identity else ""
        method = "GET" if request.method == "HEAD" else request.method
        if not parts and method == "GET":
            return JSONResponse({"sessions": [session(row) for row in await self.store.sessions(owner, project, actor)]})
        if parts and parts[0] == "context" and method == "GET":
            scope = self.engine.sources(owner, project, actor)
            if len(parts) == 1:
                return JSONResponse({"models": self.router.capabilities(), "labAuthorized": bool(actor), **await scope.context()})
            if len(parts) == 2 and JOB_ID.fullmatch(parts[1]):
                return JSONResponse(await scope.report_context(parts[1]))
        if parts == ["plan"] and method == "POST":
            return JSONResponse({"plan": await self.plan(await request_json(request, BODY_LIMIT), owner, project, actor)})
        if not parts and method == "POST":
            return await self.submit(request, owner, project, actor)
        if parts and JOB_ID.fullmatch(parts[0]):
            row = await self.store.get(owner, parts[0])
            if not row or row["project_id"] != project or not actor_scope(row, actor) or expired(row):
                raise APIError(404, "This research session is unavailable in the selected project.")
            return await self.session_route(request, row, method, parts[1:])
        raise APIError(404, "Research session endpoint not found.")

    async def plan(self, supplied, owner, project, actor):
        options = normalized_request(supplied)
        scope = actor if any(item.kind == "lab" for item in options.artifacts) else ""
        sources = self.engine.sources(owner, project, scope)
        refs = await sources.prepare(options)
        models = self.router.plan(options.modelMode)
        return compile_plan(options, refs, models, project, owner, scope)

    async def submit(self, request, owner, project, actor):
        body = request_fields(await request_json(request, BODY_LIMIT), {"request", "approvePlan", "authorizeExternal"})
        draft = await self.plan(body.get("request"), owner, project, actor)
        if body.get("approvePlan") != draft["id"]:
            raise APIError(409, "Review and approve the current plan before running it.")
        required = bool(draft["budget"]["providerRequests"])
        if required and body.get("authorizeExternal") is not True:
            raise APIError(403, "Approve the listed public provider requests before running this plan.")
        approval = {"at": utc_now(), "planId": draft["id"], "external": required}
        row = new_job(owner, project, "research-session", draft["request"]["question"], {"plan": draft, "approval": approval}, draft["id"])
        row["scope_actor"] = actor if any(item["kind"] == "lab" for item in draft["request"]["artifacts"]) else ""
        row["input_bytes"] = len(compact_json(row["input"]))
        if row["input_bytes"] > 25_000:
            raise APIError(413, "This research plan is too large. Choose fewer inputs.")
        saved, reused = await self.runner.submit(row)
        if expired(saved):
            if await self.store.remove(saved):
                saved, reused = await self.runner.submit(row)
            else:
                raise APIError(409, "This expired session is being removed. Retry the approved plan.")
        return JSONResponse({"session": session(saved), "reused": reused}, 200 if reused else 202)

    async def session_route(self, request, row, method, parts):
        owner, identity = row["workspace_hash"], row["id"]
        if not parts and method == "GET":
            return JSONResponse(session(row, detail=True))
        if not parts and method == "DELETE":
            if row["status"] in ACTIVE:
                raise APIError(409, "Cancel this research session before deleting it.")
            if not await self.store.remove(row):
                raise APIError(409, "The session changed. Refresh before deleting it.")
            return JSONResponse({"deleted": True})
        if parts == ["cancel"] and method == "POST":
            return JSONResponse(session(await self.runner.cancel(owner, identity)))
        if parts == ["resume"] and method == "POST":
            body = request_fields(await request_json(request, 1024), {"approvePlan", "authorizeExternal"})
            plan = row["input"]["plan"]
            if body.get("approvePlan") != plan["id"]:
                raise APIError(409, "Review the saved plan before resuming.")
            external = bool(plan["budget"]["providerRequests"])
            if external and body.get("authorizeExternal") is not True:
                raise APIError(403, "Confirm the listed public provider permissions before resuming.")
            if self.router.plan(plan["request"]["modelMode"]) != plan["models"]:
                raise APIError(409, "The approved provider configuration changed. Preview a new plan.")
            return JSONResponse(session(await self.runner.retry(owner, identity, external)))
        if parts == ["review"] and method == "POST":
            return await self.review(request, row)
        if len(parts) == 2 and parts[0] == "export" and method == "GET" and parts[1] in EXPORT_TYPES:
            return await while_connected(request, self.export(row, parts[1]))
        raise APIError(404, "Research session endpoint not found.")

    async def review(self, request, row):
        supplied = request_fields(await request_json(request, 1700), {"decision", "note", "revision"})
        if row["status"] != "completed" or type(supplied.get("revision")) is not int or supplied["revision"] != row["revision"]:
            raise APIError(409, "Reopen the completed research result before recording a review.")
        if supplied.get("decision") not in ("accepted-for-review", "changes-requested"):
            raise APIError(422, "Choose an output review decision.")
        output = row["result"]
        history = output.get("humanReviews", [])
        if len(history) >= 8:
            raise APIError(429, "This session has reached its review history limit.")
        entry = {"decision": supplied["decision"], "note": research_text(supplied.get("note"), 700, True),
                 "at": utc_now(), "atRevision": row["revision"], "scope": "laboratory actor" if row["scope_actor"] else "workspace"}
        changed = await self.store.patch(row, {"result": {**output, "humanReviews": [*history, entry]}})
        if not changed:
            raise APIError(409, "The research result changed. Reopen it before saving.")
        return JSONResponse(session(changed, detail=True), 201)

    async def export(self, row, kind):
        if row["status"] != "completed":
            raise APIError(409, "Complete the research session before exporting its report.")
        output = publishable(row["result"])
        name = "research-" + row["id"][:10]
        if kind == "json":
            return response_file(compact_json(output), "application/json", name + ".json")
        content = report_markdown(output)
        if kind == "md":
            return response_file("# " + text(output["title"], 200) + "\n\n" + content, "text/markdown", name + ".md")
        if self.exports.locked():
            raise APIError(429, "Research exports are busy. Retry shortly.")
        async with self.exports:
            return await self.lab.docx(text(output["title"], 200), content, name)
