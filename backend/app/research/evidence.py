import re
from collections import defaultdict
from math import isfinite
from urllib.parse import urlencode

from ..core import compact_json, sha256
from ..evidence import SPACES
from ..intelligence import scientific_terms
from ..knowledge_graph.exports import redistributable
from ..knowledge_graph.model import exact_id, https, record_link
from ..scientific_report import contains_value
from .plan import MAX_EVIDENCE

STRONG = {"human-verified", "source-matched", "independently-reviewed", "computed"}
TEXT_KINDS = {"published-finding", "document-passage"}
KINDS = TEXT_KINDS | {"metadata", "curated-record", "observation", "calculation", "digitized-estimate",
                      "prediction", "ai-interpretation", "hypothesis", "graph-link", "figure"}
CAUSAL = re.compile(r"\b(?:caus(?:e|es|ed|al)|proves?|prevent(?:ed|s)?|leads? to|is due to)\b", re.I)
PAPER_ID = re.compile(r"10\.[0-9]{4,9}/[^\s<>()]+|(?:pmid|pmcid):\s*(?:PMC)?[0-9]+", re.I)
COMPOUND_ID = re.compile(r"\b(?:(?:(?:inchi(?:key)?):\s*)?[A-Z]{14}-[A-Z]{10}-[A-Z]|(?:pubchem|cid):\s*[0-9]+|(?:chembl:\s*)?CHEMBL[0-9]+)\b", re.I)


def text(value, limit=720):
    return SPACES.sub(" ", value).strip()[:limit].encode("utf-8", "replace").decode() if isinstance(value, str) else ""


def valid_number(value):
    return type(value) in (int, float) and -1e308 <= value <= 1e308 and isfinite(value)


def id_set(data):
    identities = []
    for key in ("doi", "pmid", "pmcid"):
        found = exact_id("paper", key + ":" + str(data.get(key) or ""))
        if found:
            identities.append(":".join(found))
    return identities


def source_url(data):
    for value in id_set(data):
        scheme, name = value.split(":", 1)
        return record_link(scheme, name, "paper")
    return https(data.get("url"))


def science_link(identity, tab="", **options):
    query = {"job": identity, **({"tab": tab} if tab else {}), **options}
    return "/scientific-report?" + urlencode(query)


def locator(value):
    value = value if isinstance(value, dict) else {}
    loc = {}
    for key in ("fileId", "fileName", "sha256", "section", "table", "row", "line", "page", "paragraph", "column"):
        item = value.get(key)
        if type(item) is int and 0 <= item < 1_000_000:
            loc[key] = item
        elif isinstance(item, str) and item:
            loc[key] = item[:160]
    if isinstance(value.get("bbox"), list) and len(value["bbox"]) == 4 and all(valid_number(v) for v in value["bbox"]):
        loc["bbox"] = value["bbox"]
    return loc


def reading_value(raw):
    if raw.get("comparator", "=") != "=" or not valid_number(raw.get("value")):
        return None
    original = text(raw.get("originalValue"), 80) or str(raw["value"])
    unit = text(raw.get("unit"), 48)
    conditions = sorted((text(row.get("name"), 80), text(row.get("value"), 120)) for row in (raw.get("conditions") or [])[:10]
                        if isinstance(row, dict) and row.get("name") and row.get("value"))
    return {"metric": text(raw.get("metric") or raw.get("label"), 140), "original": original, "number": raw["value"],
            "unit": unit, "conditions": [list(pair) for pair in conditions]}


def make_evidence(kind, title, source_id, *, origin="private", quote="", source=None, href="", method="saved-record",
                  verification="pending", value=None, metadata=None, identifiers=()):
    source = source or {}
    if kind not in KINDS or not source_id:
        raise ValueError("Invalid scientific evidence identity.")
    label = text(title, 260) or "Untitled source"
    allowed_url = source_url(source)
    where = locator(source.get("location"))
    quote = text(quote, 560)
    quote_digest = sha256(quote) if quote else None
    ids = list(dict.fromkeys([*id_set(source), *(":".join(pair) for pair in identifiers)]))
    source_key = sha256(compact_json([origin, source_id, where, kind, method, value, quote_digest, href, verification, ids]))
    license = https(source.get("licenseUrl"))
    return {"id": source_key, "sourceId": source_id, "title": label, "kind": kind, "origin": origin, "quote": quote,
            "quoteDigest": quote_digest, "locator": where, "method": method, "verification": verification,
            "href": href, "url": allowed_url, "identifiers": ids, "licenseUrl": license, "value": value,
            "metadata": metadata or {}}


def excerpts(value, terms):
    body = text(value, 12000)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9])", body, maxsplit=48)
    if not parts or not parts[0]:
        return ""
    if not terms:
        return parts[0][:560]
    ranked = sorted(enumerate(parts), key=lambda item: (-len(set(scientific_terms(item[1], True)) & terms), item[0]))
    return ranked[0][1][:560].strip()


def screen(row, criteria):
    meta = row["metadata"]
    status = meta.get("review")
    if status == "exclude":
        return {**row, "screen": {"decision": "exclude", "basis": "saved researcher decision"}}
    year, designs = meta.get("year"), meta.get("designs", [])
    lo, hi = criteria["fromYear"], criteria["toYear"]
    if year and (lo and year < lo or hi and year > hi):
        return {**row, "screen": {"decision": "exclude", "basis": "publication year outside the selected range"}}
    issues = []
    if not year and (lo or hi):
        issues.append("publication year unavailable")
    if criteria["designs"] and not set(designs).intersection(criteria["designs"]):
        issues.append("study design requires review")
    if criteria["requireAbstract"] and not meta.get("abstract"):
        issues.append("abstract unavailable in the selected material")
    if issues or status == "review":
        return {**row, "screen": {"decision": "review", "basis": "; ".join(issues) or "saved researcher review pending"}}
    return {**row, "screen": {"decision": "include" if status == "include" else "candidate",
                             "basis": "saved researcher inclusion" if status == "include" else "matches selected metadata criteria"}}


def query_identifiers(question):
    references = set()
    for match in PAPER_ID.finditer(question):
        value = match[0].rstrip(".,;?").replace(" ", "")
        if parsed := exact_id("paper", value):
            references.add(":".join(parsed))
    for match in COMPOUND_ID.finditer(question):
        value = match[0].replace(" ", "")
        if ":" not in value:
            value = ("chembl:" if value.lower().startswith("chembl") else "inchi:") + value
        if parsed := exact_id("compound", value):
            references.add(":".join(parsed))
    return references


def choose(rows, ranks, question, criteria, public_ranks=None, priority=(), excluded=()):
    references = query_identifiers(question)
    result = []
    public_ranks = public_ranks or {}
    selection = {identity: index for index, identity in enumerate(priority)}
    excluded_ids = set(excluded)
    for row in rows:
        current = screen(row, criteria) if row["kind"] in TEXT_KINDS | {"metadata"} else row
        if excluded_ids.intersection({row["sourceId"], *row["identifiers"]}):
            current = {**current, "screen": {"decision": "exclude", "basis": "saved researcher decision"}}
        rank = ranks.get(row["id"], {})
        exact = len(references.intersection(row["identifiers"]))
        rank_score = rank.get("fused", 0.)
        semantic_rank = public_ranks.get(row["id"], {}).get("semanticRank")
        ai_order = selection.get(row["id"])
        reviewed = current.get("screen", {}).get("decision") == "include" or row["verification"] in STRONG
        # A bonus affects relevance only. Computation and source verification stay independent.
        fused = rank_score + exact + (.006 if rank_score and reviewed else 0)
        if semantic_rank:
            fused += .5 / (20 + semantic_rank)
        if ai_order is not None:
            fused += .08 / (1 + ai_order)
        result.append({**current, "retrieval": {**rank, "semanticRank": semantic_rank, "exactIdentity": bool(exact),
                                                  "priority": ai_order + 1 if ai_order is not None else None,
                                                  "score": round(fused, 8)}})
    return sorted(result, key=lambda item: (-item["retrieval"]["score"], item["id"]))


def compare_readings(rows):
    groups = defaultdict(list)
    issues = []
    for row in rows:
        value = row["value"]
        if value and value["metric"] and row["kind"] in {"observation", "calculation", "digitized-estimate"}:
            groups[value["metric"].casefold()].append(row)
    for group in groups.values():
        if len(group) < 2:
            continue
        first = group[0]
        for other in group[1:5]:
            a, b = first["value"], other["value"]
            if a["unit"] != b["unit"]:
                issues.append({"code": "incompatible-units", "detail": "Original units differ. Check comparability in the linked analysis.",
                               "evidenceIds": [first["id"], other["id"]]})
            elif not a["conditions"] or a["conditions"] != b["conditions"] or first["kind"] != other["kind"]:
                issues.append({"code": "incompatible-context", "detail": "Conditions or reading types differ or lack required detail.",
                               "evidenceIds": [first["id"], other["id"]]})
        if len(issues) >= 12:
            break
    return issues[:12]


def verify_claim(claim, rows):
    sentence = text(claim["text"], 360)
    supplied = claim.get("sourceId")
    possible = [row for row in rows if not supplied or supplied in {row["id"], row["sourceId"], *row["identifiers"]}]
    possible = [row for row in possible if row.get("screen", {}).get("decision") != "exclude"]
    if supplied and not possible:
        return {"status": "abstain", "code": "citation-unavailable", "evidenceIds": []}
    numeric = claim.get("value")
    if numeric:
        matches = []
        for row in possible:
            value = row["value"]
            if (not value or row["verification"] not in STRONG or row["kind"] not in {"calculation", "observation"}
                    or not contains_value(sentence, numeric + " " + claim["unit"])):
                continue
            expected = f'{value["metric"]}: {value["original"]} {value["unit"]}'
            if (numeric == value["original"] and claim["unit"] == value["unit"]
                    and sentence.rstrip(".").casefold() == expected.casefold()):
                matches.append(row)
        if matches and not CAUSAL.search(sentence):
            return {"status": "numeric-match", "code": "value-and-unit-matched", "evidenceIds": [row["id"] for row in matches[:3]]}
        return {"status": "abstain", "code": "number-unit-or-context-unverified", "evidenceIds": []}
    matches = [row for row in possible if row["kind"] in TEXT_KINDS and len(sentence) >= 20 and sentence.rstrip(".") == row["quote"].rstrip(".")]
    if matches and not CAUSAL.search(sentence):
        return {"status": "passage-match", "code": "exact-passage", "evidenceIds": [row["id"] for row in matches[:3]]}
    if matches:
        return {"status": "review", "code": "causation-requires-study-review", "evidenceIds": [row["id"] for row in matches[:3]]}
    return {"status": "abstain", "code": "support-not-located", "evidenceIds": []}


def critique(rows, request, conflicts):
    assertions = [{"text": claim["text"], **verify_claim(claim, rows)} for claim in request["claims"]]
    eligible = [row for row in rows if row.get("screen", {}).get("decision") != "exclude"]
    notes = compare_readings(eligible)
    for row in eligible:
        if row["kind"] == "graph-link" and row["metadata"].get("contradicts"):
            notes.append({"code": "conflicting-graph-evidence", "detail": "The graph retains both supporting and opposing records.",
                          "evidenceIds": [row["id"]]})
    for item in conflicts:
        ids = [row["id"] for row in eligible if row["sourceId"] in item["sources"] and row["value"]
               and row["value"]["metric"] == item["metric"] and row["verification"] in STRONG][:6]
        if len(ids) >= 2:
            notes.append({"code": "reported-contrast", "detail": "A saved analysis flagged differing compatible intervals for review.",
                          "evidenceIds": ids})
    if not any(row["retrieval"]["score"] > 0 and row["kind"] != "metadata" for row in eligible):
        notes.append({"code": "insufficient-evidence", "detail": "No relevant supporting passage or eligible estimate was retrieved.",
                      "evidenceIds": []})
    if any(row["kind"] == "metadata" for row in eligible):
        notes.append({"code": "methods-unavailable", "detail": "Some inputs are metadata only. Check methods and limitations in the original.",
                      "evidenceIds": [row["id"] for row in eligible if row["kind"] == "metadata"][:4]})
    methods = [row for row in eligible if row["metadata"].get("missingMethods")]
    if methods:
        notes.append({"code": "reporting-markers-missing", "detail": "The saved screening run identified methodological details to check in the original.",
                      "evidenceIds": [row["id"] for row in methods[:4]]})
    return {"checks": assertions, "findings": notes[:18], "status": "review-required" if eligible else "abstain",
            "policy": "An exact match verifies provenance or the original number. Scientific interpretation requires review."}


def publishable(result):
    clean = {**result, "evidence": []}
    for row in result["evidence"]:
        if row["quote"] and not redistributable(row["licenseUrl"]):
            clean["evidence"].append({**row, "quote": "", "quoteAvailability": "open at source"})
        else:
            clean["evidence"].append(row)
    # User-entered checks can contain excerpts. Retain the linked outcome, never copy the query text into reports.
    verification = result["verification"]
    clean["verification"] = {**verification, "checks": [{k: v for k, v in row.items() if k != "text"}
                                                          for row in verification["checks"]]}
    return clean
