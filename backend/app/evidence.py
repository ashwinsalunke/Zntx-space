import json
import re

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .ai import private_credential
from .core import APIError, js_length, request_json

SPACE = "\u0009\u000a\u000b\u000c\u000d\u0020\u00a0\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2007\u2008\u2009\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
SPACES = re.compile("[" + SPACE + "]+")
FENCE = re.compile("^```(?:json)?[" + SPACE + "]*|[" + SPACE + "]*```$")
RELATIONS = {"supports", "partial", "does-not-support", "contradicts"}
MISMATCH = "The proposed passage was not found in the supplied source text."
INVALID = "The support assessment could not be validated. Inspect the source text or retry."


class EvidenceSource(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    id: str = Field(min_length=1, max_length=180)
    abstract: str = Field(max_length=12000)


class EvidencePacket(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    text: str = Field(min_length=1, max_length=80000)
    sources: list[EvidenceSource] = Field(min_length=1, max_length=6)


def failure(message=INVALID):
    return APIError(502, message, "EVIDENCE_MATCH_FAILED")


def match_evidence(packet):
    try:
        output = json.loads(FENCE.sub("", packet.text))
    except (ValueError, RecursionError) as exc:
        raise failure() from exc
    items = output.get("assessments") if isinstance(output, dict) else None
    if not isinstance(items, list) or len(items) > len(packet.sources):
        raise failure()
    allowed = {source.id for source in packet.sources}
    by_id = {}
    for item in items:
        identity = item.get("sourceId") if isinstance(item, dict) else None
        if not isinstance(identity, str) or identity not in allowed or identity in by_id:
            raise failure()
        by_id[identity] = item
    assessments = []
    for source in packet.sources:
        result = {"sourceId": source.id, "relation": "not-assessed", "quote": ""}
        item = by_id.get(source.id)
        if item is None:
            assessments.append({**result, "explanation": "No assessment was returned for this source."})
            continue
        relation, quote, explanation = (item.get(key) for key in ("relation", "quote", "explanation"))
        if (not isinstance(relation, str) or relation not in RELATIONS or not isinstance(quote, str) or js_length(quote) > 1200
                or not isinstance(explanation, str) or js_length(explanation) > 1500):
            raise failure()
        supplied = SPACES.sub(" ", source.abstract).strip(" ")
        quote = SPACES.sub(" ", quote).strip(" ")
        if not supplied:
            if quote:
                raise failure(MISMATCH)
            assessments.append({**result, "explanation": "No passage text is stored for this source."})
            continue
        exact = bool(quote) and js_length(quote) >= min(20, js_length(supplied)) and quote in supplied
        if quote and not exact:
            raise failure(MISMATCH)
        if relation != "does-not-support" and not exact:
            raise failure()
        assessments.append({**result, "relation": relation, "quote": quote, "explanation": explanation.strip(SPACE), "quoteMatched": exact})
    return {"assessments": assessments}


async def evidence_api(request, key):
    private_credential(request, key)
    try:
        packet = EvidencePacket.model_validate(await request_json(request, 768_000))
    except ValidationError as exc:
        raise APIError(400, "Invalid private evidence verification request.") from exc
    if len({source.id for source in packet.sources}) != len(packet.sources):
        raise APIError(400, "Invalid private evidence verification request.")
    return match_evidence(packet)
