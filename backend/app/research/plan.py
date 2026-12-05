import json
import re
from collections import Counter
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from ..core import APIError, sha256
from ..intelligence import build_plan, research_text, scientific_terms

VERSION = "research-session-1"
MAX_TOOLS = 14
MAX_EVIDENCE = 52
HEX_JOB = r"^[a-f0-9]{64}$"
HEX_LAB = re.compile(r"[a-f0-9]{32}\Z")
TOOL_LABELS = {
    "documents": "Read extracted documents", "literature": "Discover public records", "screening": "Read screening decisions",
    "chemistry": "Read validated chemical identity", "figure": "Inspect figure evidence",
    "statistics": "Read computed statistics", "calculate": "Calculate descriptive statistics",
    "graph": "Retrieve graph evidence", "laboratory": "Read approved laboratory observations",
    "retrieve": "Rank evidence by relevance", "semantic": "Rank public evidence with embeddings",
    "rerank": "Prioritize approved public sources", "verify": "Verify evidence and review limitations",
    "report": "Assemble the research report",
}
ArtifactKind = Literal["screening", "molecule", "figure", "analysis", "graph", "snapshot", "lab"]
REF_LIMITS = {"screening": 1, "molecule": 2, "figure": 2, "analysis": 3, "graph": 1, "snapshot": 1, "lab": 3}


class Packet(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")


class Artifact(Packet):
    kind: ArtifactKind
    id: str = Field(min_length=1, max_length=64)
    parentId: str = Field(default="", max_length=64)
    revision: int | None = Field(default=None, ge=1, le=80)


class Calculation(Packet):
    datasetId: str = Field(pattern=HEX_JOB)
    column: str = Field(min_length=1, max_length=96)
    unit: str = Field(default="", max_length=30)


class Claim(Packet):
    text: str = Field(min_length=1, max_length=360)
    sourceId: str = Field(default="", max_length=180)
    value: str = Field(default="", max_length=60)
    unit: str = Field(default="", max_length=36)


class Scope(Packet):
    fromYear: int | None = None
    toYear: int | None = None
    designs: list[str] = Field(default_factory=list, max_length=8)
    requireAbstract: bool = False


class Request(Packet):
    question: str = Field(min_length=1, max_length=320)
    reportId: str | None = Field(default=None, pattern=HEX_JOB)
    documentIds: list[str] = Field(default_factory=list, max_length=4)
    artifacts: list[Artifact] = Field(default_factory=list, max_length=10)
    calculation: Calculation | None = None
    publicQuery: str = Field(default="", max_length=240)
    modelMode: Literal["local", "semantic", "rerank"] = "local"
    tokenBudget: int = Field(default=6000, ge=512, le=16000)
    toolBudget: int = Field(default=MAX_TOOLS, ge=3, le=MAX_TOOLS)
    criteria: Scope = Field(default_factory=Scope)
    claims: list[Claim] = Field(default_factory=list, max_length=8)


class Step(Packet):
    id: str
    tool: Literal["documents", "literature", "screening", "chemistry", "figure", "statistics", "calculate", "graph",
                  "laboratory", "retrieve", "semantic", "rerank", "verify", "report"]
    dependsOn: list[str] = Field(default_factory=list, max_length=10)
    external: bool = False


def validate(cls, supplied):
    try:
        return cls.model_validate(supplied)
    except ValidationError as exc:
        fields = " / ".join(str(part) for part in exc.errors()[0]["loc"])
        raise APIError(422, ("Check the research settings for " + fields + ".") if fields else "Check the research request.") from exc


def validate_steps(values, budget):
    if not isinstance(values, list) or not 1 <= len(values) <= budget or budget > MAX_TOOLS:
        raise APIError(422, "The research plan exceeds its tool budget.")
    steps = [validate(Step, value) for value in values]
    seen = set()
    for step in steps:
        if (step.id != step.tool or step.id in seen or len(set(step.dependsOn)) != len(step.dependsOn)
                or not set(step.dependsOn) <= seen or step.external != (step.tool in {"literature", "semantic", "rerank"})):
            raise APIError(422, "The research plan contains an unavailable or circular dependency.")
        seen.add(step.id)
    if steps[-1].id != "report" or not {"retrieve", "verify"} <= seen:
        raise APIError(422, "The research plan must end with an evidence report.")
    return steps


def normalized_request(value):
    options = validate(Request, value)
    options.question = research_text(options.question, 320, True)
    options.publicQuery = research_text(options.publicQuery, 240)
    if options.modelMode != "local" and not options.publicQuery:
        raise APIError(422, "Enter a separate public query before enabling an external AI capability.")
    if options.calculation and not options.reportId:
        raise APIError(422, "Choose the report containing the calculation dataset.")
    if options.reportId and options.documentIds:
        raise APIError(422, "Choose a completed report or individual completed documents.")
    if (len(set(options.documentIds)) != len(options.documentIds)
            or any(not re.fullmatch(HEX_JOB, identity) for identity in options.documentIds)):
        raise APIError(422, "Choose valid, distinct documents.")
    counts = Counter(item.kind for item in options.artifacts)
    if any(count > REF_LIMITS[kind] for kind, count in counts.items()):
        raise APIError(422, "Choose fewer artifacts of the same type.")
    keys = set()
    for item in options.artifacts:
        key = (item.kind, item.id, item.parentId, item.revision)
        if key in keys:
            raise APIError(422, "Choose each artifact once.")
        keys.add(key)
        lab = item.kind == "lab"
        nested = item.kind == "snapshot"
        if (not (HEX_LAB.fullmatch(item.id) if lab else re.fullmatch(HEX_JOB, item.id))
                or lab != (item.revision is not None) or nested != bool(item.parentId)
                or nested and not re.fullmatch(HEX_JOB, item.parentId)):
            raise APIError(422, "Choose a valid artifact reference.")
        if item.kind not in {"molecule", "lab"} and not options.reportId:
            raise APIError(422, "Choose the owning Scientific Report for this artifact.")
    for claim in options.claims:
        for key, length in (("text", 360), ("sourceId", 180), ("value", 60), ("unit", 36)):
            setattr(claim, key, research_text(getattr(claim, key), length, key == "text"))
        if bool(claim.value) != bool(claim.unit):
            raise APIError(422, "Supply the original value and unit together for numerical checks.")
    if options.calculation:
        research_text(options.calculation.column, 96, True)
        research_text(options.calculation.unit, 30)
    options.documentIds.sort()
    options.artifacts.sort(key=lambda artifact: (artifact.kind, artifact.parentId, artifact.id, artifact.revision or 0))
    if not (options.reportId or options.documentIds or options.artifacts or options.publicQuery):
        raise APIError(422, "Choose project evidence or enter a query for a public literature search.")
    return options


def intent_for(question, has_calculation=False):
    words = set(scientific_terms(question))
    if has_calculation or words & {"calculate", "regression", "statistics", "calibration"}:
        return "numerical-review"
    if words & {"verify", "check", "supported", "citation", "evidence"}:
        return "evidence-verification"
    if words & {"compare", "comparison", "differ", "difference", "contradict"}:
        return "comparative-review"
    if words & {"plan", "planning", "gaps", "methodology", "critique", "design"}:
        return "methodology-review"
    return "literature-review"


def plan_digest(owner, project, actor, packet):
    return sha256(json.dumps([owner, project, actor, packet], sort_keys=True, separators=(",", ":"), allow_nan=False))


def compile_plan(options, pins, model, project, owner, actor):
    reference_plan = build_plan({"question": options.question, "criteria": options.criteria.model_dump(), "searchPublic": False})
    public = build_plan({"question": options.publicQuery, "searchPublic": True}) if options.publicQuery else None
    steps = []

    def add(tool, needs=()):
        steps.append(Step(id=tool, tool=tool, dependsOn=list(needs), external=tool in {"literature", "semantic", "rerank"}).model_dump())

    if options.documentIds or options.reportId:
        add("documents")
    if public:
        add("literature")
    kinds = {item.kind for item in options.artifacts}
    for tool, selected in (
        ("screening", {"screening"}), ("chemistry", {"molecule"}), ("figure", {"figure"}),
        ("statistics", {"analysis"}), ("graph", {"graph", "snapshot"}), ("laboratory", {"lab"}),
    ):
        if kinds & selected or tool == "chemistry" and pins["molecules"]:
            add(tool)
    if options.calculation:
        add("calculate")
    add("retrieve", (step["id"] for step in steps))
    last = "retrieve"
    if options.modelMode != "local":
        last = options.modelMode
        add(last, ("retrieve", "literature"))
    add("verify", (last,))
    add("report", ("verify",))
    validate_steps(steps, options.toolBudget)
    budget = {"tools": options.toolBudget, "attempts": 3, "deadlineSeconds": 120, "evidence": MAX_EVIDENCE,
              "providerRequests": (len(public["queries"]) * 3 if public else 0) + (options.modelMode != "local"),
              "modelRequests": int(options.modelMode != "local"), "modelTokens": options.tokenBudget if options.modelMode != "local" else 0}
    packet = {"version": VERSION, "intent": intent_for(options.question, bool(options.calculation)), "request": options.model_dump(),
              "steps": steps, "references": pins, "queryPlan": reference_plan, "publicQueries": public["queries"] if public else [],
              "models": model, "budget": budget}
    key = plan_digest(owner, project, actor, packet)
    return {**packet, "id": key}
