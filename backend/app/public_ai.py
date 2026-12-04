import asyncio

from starlette.responses import JSONResponse

from .ai import provider_payload, provider_text
from .ai_tasks import CONTRACT, IDENTITY, LIMITS, TASKS, compile_evidence, compile_task, needs_consent, validate_request, validate_response
from .core import APIError, request_json, utc_now, while_connected
from .evidence import EvidencePacket, EvidenceSource, match_evidence

SETUP = CONTRACT["setup"]


class PublicAI:
    def __init__(self, provider):
        self.provider = provider
        self.slots = asyncio.Semaphore(3)

    def status(self):
        config = self.provider.config
        return {**IDENTITY, "configured": config.configured, "verified": False, "missing": config.missing,
                "error": config.error, "tasks": TASKS, "limits": LIMITS, "setup": SETUP}

    async def dispatch(self, request, path):
        if path == "status" and request.method in {"GET", "HEAD"}:
            return JSONResponse(self.status())
        if request.method != "POST" or path not in {"generate", "evidence"}:
            return None
        try:
            try:
                body = await request_json(request, 2 * 1024 * 1024)
            except APIError as failure:
                if failure.status == 413:
                    raise APIError(413, "The AI request body is too large.", "INVALID_INPUT") from failure
                if failure.status == 400:
                    raise APIError(400, "Send a valid JSON request body.", "INVALID_INPUT") from failure
                raise
            fields = ({"task": "explain", "prompt": body.get("claim"), **({"evidence": body["evidence"]} if "evidence" in body else {})}
                      if path == "evidence" and isinstance(body, dict) else body)
            task, prompt, evidence = validate_request(fields)
            if any(needs_consent(item) for item in evidence) and body.get("shareWithAi") is not True:
                raise APIError(403, "Authorize sharing these document excerpts with the AI provider.", "SOURCE_CONSENT_REQUIRED")
            if path == "evidence":
                if len(prompt.encode("utf-16-le", errors="surrogatepass")) > 6000 or len(evidence) > 6:
                    raise APIError(400, "Check one claim of up to 3000 characters against at most six cited sources.", "INVALID_INPUT")
                if not any(source["abstract"] for source in evidence):
                    raise APIError(400, "No passage text was stored for this citation. Open the original paper to inspect it.", "EVIDENCE_UNAVAILABLE")
            if not self.provider.config.configured:
                if path == "evidence":
                    raise APIError(503, "ScrapeTx AI is not configured. You can still inspect the supplied source text.", "AI_NOT_CONFIGURED")
                status = self.status()
                return JSONResponse({**IDENTITY, "code": "AI_NOT_CONFIGURED", "missing": status["missing"], "setup": SETUP,
                                     "error": status["error"] or "ScrapeTx AI is not configured on this server."}, 503)
            if self.slots.locked():
                return JSONResponse({**(IDENTITY if path == "generate" else {}), "code": "AI_BUSY", "error": "ScrapeTx AI is busy. Please retry shortly."},
                                    429, headers={"Retry-After": "10"} if path == "generate" else {})
            async with self.slots:
                work = self.generate(task, prompt, evidence) if path == "generate" else self.evidence(prompt, evidence)
                async with asyncio.timeout(60):
                    return JSONResponse(await while_connected(request, work))
        except TimeoutError:
            return self.failure(path, APIError(504, "ScrapeTx AI timed out. Try a shorter request or retry later.", "AI_TIMEOUT"))
        except APIError as failure:
            return self.failure(path, failure)

    @staticmethod
    def failure(path, failure):
        if path == "evidence" and failure.code in {"AI_TIMEOUT", "AI_PROVIDER_UNAVAILABLE"}:
            return JSONResponse({"code": "EVIDENCE_CHECK_UNAVAILABLE",
                                 "error": "The evidence check could not finish. You can still inspect the source text or retry."}, 502)
        return JSONResponse({**(IDENTITY if path == "generate" else {}), "code": failure.code or "INVALID_INPUT",
                             "error": str(failure)}, failure.status)

    async def generate(self, task, prompt, evidence):
        config = self.provider.config
        response = await self.provider.call("capacity", compile_task(config, task, prompt, evidence))
        used_alternate = response.headers.get("x-scrapetx-alternate") == "1"
        attempts = int(response.headers.get("x-scrapetx-attempts", "1"))
        result = provider_payload(response)
        corrected = False
        try:
            text, citations, diagram = validate_response(task, provider_text(config, result), prompt, evidence)
        except APIError as failure:
            if failure.code != "UNVERIFIED_AI_CITATION" or not evidence or attempts >= 3:
                raise
            reply = await self.provider.call("alternate" if used_alternate else "generate", compile_task(config, task, prompt, evidence, correction=True))
            text, citations, diagram = validate_response(task, provider_text(config, provider_payload(reply)), prompt, evidence)
            corrected = True
        warnings = []
        if task == "guide":
            warnings.append("Research guidance; no literature search has been performed for this reply.")
        else:
            warnings.append("AI-generated research support; verify claims and citations against the original sources.")
            if corrected:
                warnings.append("ScrapeTx AI regenerated this response to match the supplied source identifiers.")
            if used_alternate:
                warnings.append("ScrapeTx AI used an alternate connection because the primary service was busy.")
            if not evidence:
                warnings.append("No source evidence was supplied; this response is not source-verified.")
        result = {**IDENTITY, "task": task, "text": text, "citations": citations, "evidenceSources": evidence,
                  "generatedAt": utc_now(), "warnings": warnings}
        if diagram is not None:
            result["diagram"] = diagram
        return result

    async def evidence(self, claim, sources):
        config = self.provider.config
        response = provider_payload(await self.provider.call("generate", compile_evidence(config, claim, sources)))
        try:
            checked = match_evidence(EvidencePacket(text=provider_text(config, response), sources=[
                EvidenceSource(id=source["id"], abstract=source["abstract"]) for source in sources]))
        except APIError as failure:
            if failure.code == "EVIDENCE_MATCH_FAILED":
                raise
            raise APIError(502, "The support assessment could not be validated. Inspect the source text or retry.", "EVIDENCE_MATCH_FAILED") from failure
        return {**IDENTITY, "claim": claim, **checked, "checkedAt": utc_now(), "method": "AI support assessment with exact excerpt matching",
                "limit": "This compares the claim with the supplied passage only. It does not establish that the paper or claim is scientifically correct."}
