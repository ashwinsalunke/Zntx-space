import json
import re
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from .ai import plain, provider_request
from .core import APIError, compact_json, js_length

with (Path(__file__).resolve().parents[2] / "shared" / "ai-contract.json").open(encoding="utf-8") as file:
    CONTRACT = json.load(file)

TASKS = CONTRACT["tasks"]
LIMITS = CONTRACT["limits"]
SCHEMAS = CONTRACT["schemas"]
ASSISTANT = "ScrapeTx AI"
IDENTITY = dict.fromkeys(("assistant", "provider", "model"), ASSISTANT)
CITATION = re.compile(r"\[\[cite:([^\]\r\n]+)\]\]")
CITATION_GROUP = re.compile(r"\[\[?cite:([^\]\r\n]+)\]\]?")
SOURCE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/()-]*\Z")
NODE_ID = re.compile(r"[A-Za-z0-9_-]{1,60}\Z")
EVIDENCE_KINDS = ("abstract", "pdf-page", "full-text-excerpt", "search-snippet", "document-text")
STRUCTURED = frozenset(SCHEMAS) - {"diagram", "evidence"}
GUIDE_ROUTES = [(tool, re.compile(pattern, re.ASCII)) for tool, pattern in CONTRACT["guideRoutes"]]
WORKFLOW_ERROR = "ScrapeTx AI returned an incomplete research structure. Your existing draft is safe; please retry."
DIAGRAM_ERROR = "The AI provider returned an invalid diagram. Please try again."
GUIDE_ERROR = "The research guide could not prepare a complete next step. Please try again."
TOPIC_ERROR = "The topic scan was incomplete or used an unavailable source. Please try again."


def error(status, code, text):
    raise APIError(status, text, code)


def valid(value, maximum, required=True):
    return isinstance(value, str) and js_length(value) <= maximum and (not required or bool(value.strip()))


def string_field(value, name, maximum, required=True):
    if not valid(value, maximum, False) or required and not plain(value):
        kind = "a nonempty" if required else "a"
        error(400, "INVALID_INPUT", f"{name} must be {kind} string of at most {maximum} characters.")
    return plain(value)


def evidence_url(value):
    if not isinstance(value, str) or not value.strip():
        return ""
    try:
        parts = urlsplit(value.strip())
        # URL validation for evidence is distinct from composing a provider URL.
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username or parts.password:
            return ""
        hostname = parts.hostname.lower()
        if re.search(r"[\s\\%]", hostname):
            return ""
        authority = "[" + hostname + "]" if ":" in hostname else hostname.encode("idna").decode("ascii")
        if parts.port not in {None, 443 if parts.scheme == "https" else 80}:
            authority += ":" + str(parts.port)
        return urlunsplit((parts.scheme, authority, parts.path or "/", parts.query, parts.fragment))
    except (ValueError, UnicodeError):
        return ""


def validate_request(body):
    if not isinstance(body, dict):
        error(400, "INVALID_INPUT", "Send a JSON object.")
    task = body.get("task") if isinstance(body.get("task"), str) else None
    task = CONTRACT["aliases"].get(task, task)
    if task not in TASKS:
        error(400, "INVALID_TASK", "Choose one of: " + ", ".join(TASKS) + ".")
    prompt = string_field(body.get("prompt"), "prompt", LIMITS["prompt"])
    records = body.get("evidence", [])
    if not isinstance(records, list):
        error(400, "INVALID_INPUT", "evidence must be an array.")
    if task == "guide" and records:
        error(400, "INVALID_INPUT", "Use research synthesis for evidence; the guide helps plan your next step.")
    if len(records) > LIMITS["evidence"]:
        error(400, "INVALID_INPUT", f"Provide at most {LIMITS['evidence']} evidence records.")
    sources, identifiers = [], set()
    for index, record in enumerate(records):
        name = f"evidence[{index}]"
        if not isinstance(record, dict):
            error(400, "INVALID_INPUT", name + " must be an object.")
        source_id = string_field(record.get("id"), name + ".id", 180)
        if not SOURCE_ID.fullmatch(source_id) or source_id in identifiers:
            error(400, "INVALID_INPUT", "Evidence identifiers must be unique letters, digits, periods, underscores, colons, slashes, parentheses, or hyphens.")
        identifiers.add(source_id)
        title = string_field(record.get("title"), name + ".title", 1000)
        abstract = string_field(record.get("abstract") if record.get("abstract") is not None else "", name + ".abstract", LIMITS["abstract"], False)
        url = string_field(record.get("url") if record.get("url") is not None else "", name + ".url", 2000, False)
        if url and not evidence_url(url):
            error(400, "INVALID_INPUT", "Evidence URLs must use HTTP or HTTPS without credentials.")
        source = {"id": source_id, "title": title, "url": url, "abstract": abstract}
        if kind := record.get("kind"):
            source["kind"] = kind if kind in EVIDENCE_KINDS else "full-text-excerpt" if str(record.get("coverage", "")).startswith("full-text") else "abstract"
        if "page" in record:
            page = record["page"]
            if type(page) not in {int, float} or not 1 <= page <= 20000 or page != int(page):
                error(400, "INVALID_INPUT", "Evidence page must be a positive PDF page number.")
            source["page"] = int(page)
        if pdf := evidence_url(record.get("pdf")):
            source["pdf"] = pdf
        if record.get("documentId"):
            source["documentId"] = str(record["documentId"])[:180]
        sync = record.get("librarySync")
        if isinstance(sync, dict) and sync.get("provider") == "mendeley" and valid(sync.get("remoteId"), 200, False):
            source["librarySync"] = {"provider": "mendeley", "remoteId": sync["remoteId"]}
        sources.append(source)
    if js_length(compact_json({"prompt": prompt, "evidence": sources}).decode()) > LIMITS["total"]:
        error(400, "INVALID_INPUT", f"Prompt and evidence together must be at most {LIMITS['total']} characters.")
    if task in {"workflow-paper", "workflow-slides", "topic-scan"} and not any(source["abstract"].strip() for source in sources):
        error(400, "INVALID_INPUT", "Select a source with an abstract or available full text before generating a paper or slides.")
    return task, prompt, sources


def needs_consent(source):
    return source.get("kind") in ("pdf-page", "document-text") and (
        source.get("librarySync", {}).get("provider") == "mendeley" or not (evidence_url(source.get("pdf")) or evidence_url(source.get("url")))
    )


def compile_task(config, task, prompt, evidence, *, correction=False):
    if task == "guide":
        context = CONTRACT["instructions"][task].replace("{guide_catalog}", compact_json(CONTRACT["guideCatalog"]).decode())
        return provider_request(config, "You are " + ASSISTANT + ". " + context, prompt, SCHEMAS[task])
    markers = ", ".join("[[cite:" + item["id"] + "]]" for item in evidence)
    rule = CONTRACT["evidenceRule"].format(markers=markers) if evidence else "No source identifiers are available. Do not emit citation markers."
    output = "Output only the required JSON structure. Use plain text or Markdown inside its string fields without raw HTML or executable code."
    if task not in STRUCTURED:
        output = "Output plain text/Markdown without raw HTML or executable code."
    system = CONTRACT["system"].format(task_instruction=CONTRACT["instructions"][task], evidence_rule=rule,
                                       planning=" inside the note field" if task == "workflow-plan" else "", output_rule=output) + " "
    if task == "diagram":
        system += "Follow the JSON diagram format exactly."
    if correction:
        system += CONTRACT["correction"]
    citation_instructions = ("Cite each supported finding. Allowed citation markers: " + markers +
                             ". Never cite any other identifier. For several sources, emit a separate marker for each source."
                             if evidence else "No evidence was supplied. Label this response as not source-verified.")
    user = compact_json({"request": prompt, "evidence": evidence, "citationInstructions": citation_instructions}).decode()
    return provider_request(config, system, user, SCHEMAS.get(task))


def compile_evidence(config, claim, sources):
    return provider_request(config, CONTRACT["claimSystem"], compact_json({"claim": claim, "sources": sources}).decode(), SCHEMAS["evidence"])


def object_output(text, message):
    try:
        data = json.loads(re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I))
    except (ValueError, RecursionError):
        error(502, "INVALID_AI_OUTPUT", message)
    if not isinstance(data, dict):
        error(502, "INVALID_AI_OUTPUT", message)
    return data


def objects(value, minimum, maximum):
    return isinstance(value, list) and minimum <= len(value) <= maximum and all(isinstance(item, dict) for item in value)


def guide_output(data, prompt):
    steps, suggestions, actions = (data.get(key) for key in ("steps", "suggestions", "actions"))
    if (not valid(data.get("reply"), 5000) or not valid(data.get("topic"), 500, False) or not valid(data.get("question"), 400, False)
            or not isinstance(steps, list) or not 1 <= len(steps) <= 4 or any(not valid(step, 500) for step in steps)
            or not isinstance(suggestions, list) or len(suggestions) > 3 or any(not valid(item, 200) for item in suggestions)
            or not isinstance(actions, list) or len(actions) > 3 or any(not isinstance(item, str) or item not in CONTRACT["guideCatalog"] for item in actions)):
        error(502, "INVALID_AI_OUTPUT", GUIDE_ERROR)
    try:
        parsed = json.loads(prompt)
        request = parsed.get("request", "") if isinstance(parsed, dict) else ""
        request = request if isinstance(request, str) else ""
    except (ValueError, RecursionError):
        request = prompt
    preferred = next((tool for tool, regex in GUIDE_ROUTES if regex.search(request.lower())), None)
    actions = list(dict.fromkeys(actions))
    if preferred:
        actions = [preferred, *(item for item in actions if item != preferred)][:3]
    return {"reply": data["reply"].strip(), "steps": [step.strip() for step in steps], "topic": data["topic"].strip(),
            "question": data["question"].strip(), "suggestions": list(dict.fromkeys(suggestions)), "actions": actions}


def topic_output(data):
    if not valid(data.get("summary"), 5000) or not objects(data.get("topics"), 3, 6):
        error(502, "INVALID_AI_OUTPUT", TOPIC_ERROR)
    fields = {"title": 180, "question": 600, "whyNow": 1800, "approach": 1400, "firstStep": 800, "limitation": 900}
    topics, titles = [], set()
    item_schema = SCHEMAS["topic-scan"]["properties"]["topics"]["items"]["properties"]
    for row in data["topics"]:
        if any(not valid(row.get(key), cap) for key, cap in fields.items()) or any(
                row.get(key) not in item_schema[key]["enum"] for key in ("method", "difficulty")):
            error(502, "INVALID_AI_OUTPUT", TOPIC_ERROR)
        item = {key: row[key].strip() for key in fields}
        title = item["title"].lower()
        if title in titles or not CITATION.search(item["whyNow"]):
            error(502, "INVALID_AI_OUTPUT", TOPIC_ERROR)
        titles.add(title)
        topics.append({**item, "method": row["method"], "difficulty": row["difficulty"],
                      "sourceIds": list(dict.fromkeys(CITATION.findall(compact_json(item).decode())))})
    return {"summary": data["summary"].strip(), "topics": topics}


def workflow_output(task, text, prompt):
    data = object_output(text, WORKFLOW_ERROR)
    if task == "guide":
        return guide_output(data, prompt)
    if task == "topic-scan":
        return topic_output(data)
    if task == "workflow-plan":
        if not valid(data.get("query"), 500) or not valid(data.get("title"), 200):
            error(502, "INVALID_AI_OUTPUT", WORKFLOW_ERROR)
        return {"query": data["query"].strip(), "title": data["title"].strip(), "note": "Search planning; not source-verified findings."}
    if task == "workflow-paper":
        if not valid(data.get("title"), 200) or not objects(data.get("sections"), 2, 12):
            error(502, "INVALID_AI_OUTPUT", WORKFLOW_ERROR)
        sections = []
        for item in data["sections"]:
            if (not valid(item.get("heading"), 200) or not valid(item.get("content"), 25000)
                    or item["heading"].strip().lower() in {"references", "bibliography"}):
                error(502, "INVALID_AI_OUTPUT", WORKFLOW_ERROR)
            sections.append({key: item[key].strip() for key in ("heading", "content")})
        if js_length(compact_json(sections).decode()) > 80000:
            error(502, "INVALID_AI_OUTPUT", WORKFLOW_ERROR)
        return {"title": data["title"].strip(), "sections": sections}
    if not objects(data.get("slides"), 2, 20):
        error(502, "INVALID_AI_OUTPUT", WORKFLOW_ERROR)
    slides = []
    for item in data["slides"]:
        if (not valid(item.get("title"), 180) or not valid(item.get("content"), 4000, False) or not valid(item.get("notes"), 5000, False)
                or item.get("layout") not in ("title", "content", "two-column")):
            error(502, "INVALID_AI_OUTPUT", WORKFLOW_ERROR)
        slides.append({**{key: item[key].strip() for key in ("title", "content", "notes")}, "layout": item["layout"]})
    return {"slides": slides}


def validate_diagram(text):
    data = object_output(text, DIAGRAM_ERROR)
    if (not valid(data.get("title"), 300, False) or not valid(data.get("summary"), 16000, False)
            or not objects(data.get("nodes"), 1, 40) or not objects(data.get("edges"), 0, 100)):
        error(502, "INVALID_AI_OUTPUT", DIAGRAM_ERROR)
    ids, nodes, edges = set(), [], []
    for node in data["nodes"]:
        identity = node.get("id")
        if not isinstance(identity, str) or not NODE_ID.fullmatch(identity) or identity in ids or not valid(node.get("label"), 500):
            error(502, "INVALID_AI_OUTPUT", DIAGRAM_ERROR)
        ids.add(identity)
        nodes.append({"id": identity, "label": plain(node["label"])})
    for edge in data["edges"]:
        start, end, label = edge.get("from"), edge.get("to"), edge.get("label", "")
        if not isinstance(start, str) or start not in ids or not isinstance(end, str) or end not in ids or not valid(label, 300, False):
            error(502, "INVALID_AI_OUTPUT", DIAGRAM_ERROR)
        edges.append({"from": start, "to": end, "label": plain(label)})
    return {"title": plain(data["title"]), "summary": plain(data["summary"]), "nodes": nodes, "edges": edges}


def validate_response(task, text, prompt, sources):
    available = {source["id"]: source for source in sources}
    invalid = False

    def normalize(match):
        nonlocal invalid
        names = [name.strip() for name in re.split("[,;]", match[1])]
        if any(name not in available for name in names):
            invalid = True
            return match[0]
        return " ".join(f"[[cite:{name}]]" for name in names)

    text = CITATION_GROUP.sub(normalize, text)
    if task in STRUCTURED:
        text = compact_json(workflow_output(task, text, prompt)).decode()
    identities = list(dict.fromkeys(CITATION.findall(text)))
    if invalid or any(ident not in available for ident in identities):
        error(502, "UNVERIFIED_AI_CITATION", "The AI response cited an evidence identifier that was not supplied. Please try again.")
    if available and not identities and task in {"synthesis", "draft", "explain", "workflow-paper", "workflow-slides"}:
        error(502, "UNVERIFIED_AI_CITATION", "The AI response did not cite the supplied evidence. Please try again.")
    artifact = validate_diagram(text) if task == "diagram" else None
    return (artifact["summary"] if artifact else text), [available[item] for item in identities], artifact
