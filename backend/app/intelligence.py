import re
import unicodedata
from datetime import datetime, timezone
from math import isfinite

from .core import APIError, js_length, request_json, workspace_token
from .workspace import is_project

DESIGNS = frozenset({"randomized", "cohort", "case-control", "cross-sectional", "qualitative",
                     "systematic-review", "diagnostic-accuracy", "case-series"})
TERMINOLOGY = [
    ("randomized controlled trial", "randomised controlled trial", "rct", "rcts"),
    ("systematic review", "systematic literature review"),
    ("hypertension", "high blood pressure"),
    ("cardiovascular disease", "cardiovascular diseases", "cvd"),
    ("chronic kidney disease", "ckd", "chronic renal disease"),
    ("type 2 diabetes", "type 2 diabetes mellitus", "t2dm"),
    ("stroke", "cerebrovascular accident"),
    ("adverse event", "adverse events", "side effects"),
    ("quality of life", "health-related quality of life", "hrqol"),
    ("cohort study", "longitudinal cohort"),
    ("animal rehabilitation", "wildlife rehabilitation"),
    ("photovoltaic", "solar cell"),
    ("antimicrobial resistance", "antibiotic resistance", "amr"),
]
CONCEPTS = [(aliases, re.compile(r"(?<![^\W_])(?:" + "|".join(re.escape(alias) for alias in sorted(aliases, key=len, reverse=True))
                                + r")(?![^\W_])", re.I)) for aliases in TERMINOLOGY]
STOP = frozenset("a about an and are as at by can do does for from how i in is it of on or the that to was were what which with would study studies research paper papers".split())
CONTROL = re.compile(r"[\x00-\x1f\x7f]")
UNSET = object()


def scientific_terms(text, canonical=False):
    text = unicodedata.normalize("NFKC", text).lower()
    if canonical:
        for aliases, pattern in CONCEPTS:
            text = pattern.sub(aliases[0].replace(" ", "_"), text)
    return [term for term in re.findall(r"\w+", text) if js_length(term) > 1 and term not in STOP]


def research_text(value, limit, required=False):
    if (value is UNSET or value == "") and not required:
        return ""
    if not isinstance(value, str) or js_length(value) > limit or CONTROL.search(value) or required and not value.strip():
        raise APIError(400, "Check the length and format of the research inputs.")
    return " ".join(value.split())


def publication_year(value):
    if value is UNSET or value is None or value == "":
        return None
    if type(value) not in {int, float} or not 1800 <= value <= datetime.now(timezone.utc).year + 1 or not isfinite(value) or int(value) != value:
        raise APIError(400, "Enter a valid publication year.")
    return int(value)


def build_plan(data):
    if not isinstance(data, dict):
        raise APIError(400, "Provide a research question.")
    question = research_text(data.get("question", UNSET), 320, True)
    outcome = research_text(data.get("outcome", UNSET), 100)
    population = research_text(data.get("population", UNSET), 100)
    criteria = data.get("criteria")
    if criteria is None:
        criteria = {}
    if not isinstance(criteria, dict):
        raise APIError(400, "Choose supported study designs and screening settings.")
    designs = criteria.get("designs")
    if designs is None:
        designs = []
    if (not isinstance(designs, list) or len(designs) > 8 or any(not isinstance(item, str) or item not in DESIGNS for item in designs)
            or "requireAbstract" in criteria and type(criteria["requireAbstract"]) is not bool
            or "searchPublic" in data and type(data["searchPublic"]) is not bool):
        raise APIError(400, "Choose supported study designs and screening settings.")
    lower, upper = (publication_year(criteria.get(key, UNSET)) for key in ("fromYear", "toYear"))
    if lower is not None and upper is not None and lower > upper:
        raise APIError(400, "The starting year must come before the ending year.")
    if not scientific_terms(question):
        raise APIError(400, "Enter a specific research question.")
    focused = " ".join(filter(None, (question.rstrip("?"), population, outcome)))[:480]
    alternate = focused
    expansions = []
    for aliases, pattern in CONCEPTS:
        matches = list(pattern.finditer(focused))
        if not matches:
            continue
        used = {match.group().lower() for match in matches}
        synonym = next((alias for alias in aliases if alias not in used), None)
        if synonym is None:
            continue
        alternate = pattern.sub(synonym, alternate)
        expansions.append({"term": matches[0].group(), "synonym": synonym})
        if len(expansions) == 4:
            break
    queries = [{"query": focused, "purpose": "Research question and supplied context"}]
    if alternate != focused:
        queries.append({"query": alternate[:480], "purpose": "Controlled terminology expansion"})
    return {"question": question, "population": population, "outcome": outcome, "searchPublic": data.get("searchPublic") is not False,
            "expansions": expansions, "queries": queries, "criteria": {"fromYear": lower, "toYear": upper,
            "designs": sorted(set(designs)), "requireAbstract": criteria.get("requireAbstract") is True}}


async def planning_api(request):
    owner = workspace_token(request)
    project = request.headers.get("x-research-project", "")
    if js_length(project) > 512 or CONTROL.search(project):
        raise APIError(400, "A scientific input field is invalid or exceeds its length limit.")
    if project.strip() and not is_project(await request.app.state.workspaces.get(owner, "projects", project.strip())):
        raise APIError(404, "Choose a project in your workspace.")
    return {"plan": build_plan(await request_json(request, 16 * 1024))}
