import time
from math import fsum

from ..core import APIError, compact_json, sha256, utc_now
from ..ranking import Candidate, RankRequest, bm25
from .evidence import STRONG, TEXT_KINDS, choose, critique, query_identifiers
from .plan import MAX_EVIDENCE, TOOL_LABELS, VERSION, Request, plan_digest, validate_steps
from .providers import public_search
from .sources import Sources, statistics_evidence

COMPLETED = {"complete", "limited"}
CHECKPOINT_BYTES = 470_000
REVIEW_ACTIONS = {
    "insufficient-evidence": "Find a source with a directly relevant methods or results section.",
    "methods-unavailable": "Retrieve the full methods and extract the outcome definitions and analysis population.",
    "reporting-markers-missing": "Check the reported sampling method, controls, and analysis assumptions.",
    "incompatible-units": "Confirm the unit definitions in the original records before attempting a comparison.",
    "incompatible-context": "Compare the measurement context and distinguish observations from estimates.",
    "conflicting-graph-evidence": "Inspect the supporting and opposing records separately with their original conditions.",
    "reported-contrast": "Review the effect intervals, denominators, and eligibility criteria in the saved comparison.",
}


def new_state():
    return {"version": VERSION, "steps": {}, "rows": [], "warnings": [], "search": [],
            "receipts": [], "conflicts": [], "excluded": [], "ranks": {}, "semantic": {}, "priority": [], "cacheHits": 0}


def add_rows(state, rows, bound=MAX_EVIDENCE):
    known = {row["id"] for row in state["rows"]}
    for row in rows:
        if len(known) >= bound:
            state["warnings"].append("The evidence display reached its bounded source limit.")
            break
        if row["id"] not in known:
            state["rows"].append(row)
            known.add(row["id"])


def usage_summary(state):
    steps = list(state["steps"].values())
    metadata = state["receipts"]
    searches = state["search"]
    actual_search = sum(len(row["attempts"]) for row in searches)
    failures = sum(item["status"] in {"limited", "failed"} for item in steps)
    model_failed = sum(item.get("outcome") != "received" or item.get("validated") is False for item in metadata)
    costs = [item["estimatedUsd"] for item in metadata if item.get("estimatedUsd") is not None]
    unconfirmed = any(item.get("unconfirmed") for item in steps)
    return {"toolCalls": sum(item["executions"] for item in steps), "reusedSteps": sum(item.get("resumed", 0) for item in steps),
            "publicRequests": actual_search, "providerRetries": sum(max(0, len(row["attempts"]) - 1) for row in searches),
            "modelRequests": len(metadata), "embeddingRequests": sum(row["kind"] == "embedding" for row in metadata),
            "generationRequests": sum(row["kind"] != "embedding" for row in metadata), "cacheHits": state["cacheHits"],
            "publicCacheHits": sum(row.get("cached", False) for row in searches),
            "inputTokens": sum(item.get("inputTokens") or 0 for item in metadata) if any(item.get("inputTokens") is not None for item in metadata) else None,
            "outputTokens": sum(item.get("outputTokens") or 0 for item in metadata) if any(item.get("outputTokens") is not None for item in metadata) else None,
            "inputTokenEstimate": sum(item.get("inputTokenEstimate") or 0 for item in metadata),
            "estimatedUsd": round(fsum(costs), 8) if costs else (0.0 if not metadata and not unconfirmed else None),
            "unknownCost": unconfirmed or len(costs) < len(metadata), "unconfirmedExternalWork": unconfirmed,
            "errors": max(failures, model_failed), "retriedTools": sum(max(0, item["executions"] - 1) for item in steps),
            "processingMs": sum(item.get("elapsedMs", 0) for item in steps), "receipts": metadata}


def state_summary(state):
    if not state:
        return None
    return {"steps": state["steps"], "warnings": state["warnings"], "search": state["search"], "usage": usage_summary(state),
            "evidenceCount": len(state["rows"])}


def candidates(rows, question):
    entries = [Candidate(id=row["id"], title=row["title"], text=row["quote"], publicText="") for row in rows]
    scores = bm25(question, entries)
    references = query_identifiers(question)
    exact = {row["id"] for row in rows if references.intersection(row["identifiers"])}
    return sorted(entries, key=lambda entry: (entry.id not in exact, -scores[entry.id], entry.id))[:32]


def assemble(verification, state, job, plan):
    rows = verification["evidence"]
    findings = verification["review"]
    verified = set()
    for item in findings["checks"]:
        verified.update(evidence for evidence in item["evidenceIds"])
    ranked = [row for row in rows if row.get("screen", {}).get("decision") != "exclude"]
    selected = []
    for row in ranked:
        if len(selected) >= 16 and row["id"] not in verified:
            continue
        if row["kind"] in TEXT_KINDS and row["quote"] and row["retrieval"]["score"] > 0:
            selected.append({"section": "literature", "kind": "quoted-passage", "evidenceId": row["id"]})
        elif row["kind"] in {"calculation", "observation"} and row["value"] and row["verification"] in STRONG:
            selected.append({"section": "results", "kind": "recorded-value", "evidenceId": row["id"]})
    by_id = {row["id"]: row for row in rows}
    # A single audit drops unresolved or ineligible references; report text never supplies its own quantities.
    accepted = [row for row in selected if row["evidenceId"] in by_id
                and by_id[row["evidenceId"]].get("screen", {}).get("decision") != "exclude"]
    cited = [row for row in ranked if row["id"] in {item["evidenceId"] for item in accepted}]
    limitations = [
        "Coverage is limited to the approved sources, retrieval limits and selected project artifacts.",
        "An exact passage is evidence of what the source states. The study design and wider context still require review.",
        "Numerical values retain original units and saved methods. Exploratory graph edges do not establish causal findings.",
    ]
    if not accepted:
        limitations.append("The selected evidence was insufficient for a grounded result.")
    if state["warnings"]:
        limitations.extend(dict.fromkeys(state["warnings"]))
    next_steps = []
    if cited:
        next_steps.append({"status": "proposed", "action": "Review outcome definitions, units and assumptions in the original source records.",
                           "evidenceIds": [row["id"] for row in cited[:4]]})
    gaps = []
    for finding in findings["findings"][:8]:
        if action := REVIEW_ACTIONS.get(finding["code"]):
            gaps.append({"code": finding["code"], "detail": finding["detail"], "evidenceIds": finding["evidenceIds"]})
            if not any(item["action"] == action for item in next_steps):
                next_steps.append({"status": "proposed", "action": action, "evidenceIds": finding["evidenceIds"]})
    return {"title": job["title"], "sessionId": job["id"], "version": VERSION,
            "objective": plan["request"]["question"], "intent": plan["intent"], "references": plan["references"],
            "evidence": rows, "statements": accepted, "verification": {
                **findings, "status": "review-required" if accepted else "abstain",
            }, "gaps": gaps, "limitations": list(dict.fromkeys(limitations)), "proposedFollowup": next_steps,
            "audit": {"passes": 1, "excludedStatements": len(selected) - len(accepted)}, "planId": plan["id"],
            "reproducibility": {"engine": VERSION, "tools": plan["steps"], "budget": plan["budget"],
                                "screening": plan["request"]["criteria"], "calculation": plan["request"]["calculation"]},
            "model": plan["models"], "search": state["search"]}


class ResearchEngine:
    def __init__(self, science, statistics, lab, ranker, router, europe):
        self.science, self.stats, self.lab = science, statistics, lab
        self.ranker, self.router, self.europe = ranker, router, europe

    def sources(self, owner, project, actor):
        return Sources(self.science, self.stats, self.lab, owner, project, actor)

    async def run(self, job, progress, usage, save):
        plan = job["input"]["plan"]
        owner, project, actor = (job[key] for key in ("workspace_hash", "project_id", "scope_actor"))
        options = Request.model_validate(plan["request"])
        expected = plan_digest(owner, project, actor, {key: value for key, value in plan.items() if key != "id"})
        if plan["version"] != VERSION or plan["id"] != expected:
            raise APIError(409, "The saved research plan version or digest is unavailable. Preview a new plan.")
        if any(step["external"] for step in plan["steps"]) and job["input"]["approval"].get("external") is not True:
            raise APIError(403, "The external actions have no recorded approval.")
        sources = self.sources(owner, project, actor)
        if await sources.prepare(options) != plan["references"]:
            raise APIError(409, "Evidence changed after approval. Preview a new plan with the current sources.")
        state = job.get("checkpoint") or new_state()
        if state["version"] != VERSION:
            raise APIError(409, "The saved checkpoint needs its original research engine version.")
        steps = validate_steps(plan["steps"], plan["budget"]["tools"])
        output = None
        for index, step in enumerate(steps):
            if step.id != "report":
                previous = state["steps"].get(step.id)
                if previous and previous["status"] in COMPLETED:
                    previous["resumed"] = previous.get("resumed", 0) + 1
                    continue
            else:
                previous = state["steps"].get(step.id)
                if previous and previous["status"] in COMPLETED and "output" in state:
                    return self.result(state, job)
            if any(state["steps"].get(key, {}).get("status") not in COMPLETED for key in step.dependsOn):
                raise APIError(409, "A required research checkpoint is unavailable.")
            await sources.require_actor()
            await progress(7 + round(86 * index / len(steps)), TOOL_LABELS[step.id])
            if previous and previous["status"] == "running" and step.external:
                previous.update(status="limited", unconfirmed=True, finishedAt=utc_now())
                state["warnings"].append("An external step was interrupted after reservation. Its outcome and cost are unconfirmed.")
                await save(state)
                continue
            if sum(item["executions"] for item in state["steps"].values()) >= plan["budget"]["tools"]:
                raise APIError(409, "The approved tool budget is exhausted. Preview a smaller plan or raise the tool limit.")
            tick = time.monotonic()
            entry = {"status": "running", "executions": (previous or {}).get("executions", 0) + 1,
                     "startedAt": utc_now(), "elapsedMs": (previous or {}).get("elapsedMs", 0), "attempt": job["attempt"]}
            state["steps"][step.id] = entry
            await save(state)
            try:
                limit = await self.step(step.id, plan, state, sources, job)
                entry.update(status="limited" if limit else "complete", finishedAt=utc_now())
                if limit:
                    state["warnings"].append(limit)
            except APIError as exc:
                entry.update(status="failed", finishedAt=utc_now(), code=exc.code or "STEP_FAILED",
                             elapsedMs=entry["elapsedMs"] + round((time.monotonic() - tick) * 1000))
                await save(state)
                raise
            entry["elapsedMs"] += round((time.monotonic() - tick) * 1000)
            await sources.require_actor()
            if len(compact_json(state)) > CHECKPOINT_BYTES:
                raise APIError(413, "The saved evidence exceeded the session limit. Choose a smaller set of sources.")
            await save(state)
        return self.result(state, job)

    @staticmethod
    def result(state, job):
        if "output" not in state:
            raise APIError(503, "The session has no completed output. Retry from its last valid checkpoint.")
        return {**state["output"], "steps": state["steps"], "usage": usage_summary(state), "approvedAt": job["input"]["approval"]["at"]}

    async def step(self, key, plan, state, source, job):
        request = plan["request"]
        question = plan["queryPlan"]["queries"][0]["query"]
        if key == "documents":
            add_rows(state, source.document_evidence(question))
        elif key == "literature":
            scope = (source.owner, source.project, job["scope_actor"])
            rows, activity = await public_search(self.europe, plan["publicQueries"], scope)
            add_rows(state, rows)
            state["search"] = activity
            if any(entry["status"] != "complete" for entry in activity):
                return "At least one approved public query was unavailable. Local evidence remains available."
        elif key == "screening":
            rows, state["conflicts"], state["excluded"] = source.screening_evidence(question)
            add_rows(state, rows)
        elif key == "chemistry":
            rows, incomplete = await source.chemistry_evidence()
            add_rows(state, rows)
            if incomplete:
                return "Some saved structures could only supply their original descriptors. Exact identity enrichment was unavailable."
        elif key == "figure":
            add_rows(state, source.figure_evidence())
        elif key in {"statistics", "calculate"}:
            report = request["reportId"]
            records = source.artifacts["analysis"]
            if key == "calculate":
                settings = request["calculation"]
                result = await self.stats.compute(source.owner, report, {
                    "datasetId": settings["datasetId"],
                    "spec": {"method": "descriptive", "columns": {"y": settings["column"]},
                             "units": {"y": settings["unit"]} if settings["unit"] else {}},
                })
                state["cacheHits"] += int(result["reused"])
                records = [result]
            for record in records:
                add_rows(state, statistics_evidence(record, report))
        elif key == "graph":
            add_rows(state, source.graph_evidence(question))
        elif key == "laboratory":
            add_rows(state, source.lab_evidence())
        elif key == "retrieve":
            if state["rows"]:
                rank = RankRequest(workspace=source.owner, project=sha256("phase7-local:" + source.project), query=question,
                                   studies=candidates(state["rows"], question), external=False)
                result = await self.ranker.rank(rank, persist_concepts=False)
                state["ranks"] = result["ranks"]
        elif key in {"semantic", "rerank"}:
            try:
                outcome = await self.router.run(key, plan, source.owner, source.project, state["rows"])
            except APIError as exc:
                if exc.status == 409:
                    raise
                return "The approved public AI step was unavailable. Local ranking was retained."
            state["semantic"], state["priority"] = outcome["ranks"], outcome["priority"]
            state["receipts"] += outcome["receipts"]
            state["cacheHits"] += outcome["cacheHits"]
            return outcome["warning"]
        elif key == "verify":
            state["rows"] = choose(state["rows"], state["ranks"], question, request["criteria"], state["semantic"],
                                   state["priority"], state["excluded"])
            state["verification"] = critique(state["rows"], request, state["conflicts"])
        elif key == "report":
            state["output"] = assemble({"review": state["verification"], "evidence": state["rows"]}, state, job, plan)
        return None
