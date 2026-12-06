import asyncio
import base64
import json
import math
import re
import time
from collections import OrderedDict
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from xml.etree import ElementTree as XML

import httpx
from defusedxml import ElementTree as safe_xml
from defusedxml.common import DefusedXmlException
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.responses import JSONResponse

from .ai import private_credential
from .core import APIError, request_json, utc_now, while_connected

ROOT = "https://www.ebi.ac.uk/europepmc/webservices/rest"
PMC_OAI_URL = "https://pmc.ncbi.nlm.nih.gov/api/oai/v1/mh/"
OAI_SOURCE = "PubMed Central OAI-PMH"
OAI_NS = {"oai": "http://www.openarchives.org/OAI/2.0/"}
XML.register_namespace("xlink", "http://www.w3.org/1999/xlink")
PMC_ID = re.compile(r"PMC\d{1,12}\Z")
CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class EuropeRequest(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")
    query: str | None = Field(default=None, max_length=600)
    pmcid: str | None = Field(default=None, max_length=15)


def retry_after(value):
    if not value:
        return None
    if value.isdecimal():
        return int(value) * 1000 if len(value) < 12 else 2_200_001
    try:
        target = parsedate_to_datetime(value)
        if target.tzinfo is None:
            target = target.replace(tzinfo=timezone.utc)
        return max(0, round((target - datetime.now(timezone.utc)).total_seconds() * 1000))
    except (TypeError, ValueError, OverflowError):
        return None


def failure(status, code, message, attempts, retry=False, hint=None, *, source="Europe PMC"):
    data = {"error": message, "code": code, "source": source, "attempts": attempts, "retryable": retry}
    if hint is not None:
        data["retryAfterMs"] = hint
    return JSONResponse(data, status)


def open_article_from_oai(raw, pmcid):
    root = safe_xml.fromstring(raw, forbid_dtd=True)
    if root.tag != "{" + OAI_NS["oai"] + "}OAI-PMH":
        raise ValueError("Invalid OAI envelope.")
    notice = root.find("oai:error", OAI_NS)
    if notice is not None and notice.get("code") in {"cannotDisseminateFormat", "idDoesNotExist", "noRecordsMatch"}:
        return None
    record = root.find("oai:GetRecord/oai:record", OAI_NS)
    if record is None:
        raise ValueError("Missing OAI record.")
    header = record.find("oai:header", OAI_NS)
    if header is None or header.findtext("oai:identifier", namespaces=OAI_NS) != "oai:pubmedcentral.nih.gov:" + pmcid[3:]:
        raise ValueError("Wrong OAI record identifier.")
    if header.get("status") == "deleted" or "pmc-open" not in [item.text for item in header.findall("oai:setSpec", OAI_NS)]:
        return None
    article = record.find("./oai:metadata/{*}article", OAI_NS)
    if article is None or article.find("./{*}body") is None:
        raise ValueError("Missing article content.")
    ids = [item.text.strip().upper().removeprefix("PMC")
           for item in article.findall("./{*}front/{*}article-meta/{*}article-id")
           if item.get("pub-id-type") in {"pmcid", "pmc"} and item.text]
    if not ids or any(value != pmcid[3:] for value in ids):
        raise ValueError("Wrong article identifier.")
    # The same standalone JATS contract is consumed by the preview and document processor.
    if article.tag.startswith("{"):
        namespace = article.tag.split("}", 1)[0] + "}"
        for element in article.iter():
            element.tag = element.tag.removeprefix(namespace)
    return XML.tostring(article, encoding="utf-8")


class EuropePMC:
    def __init__(self, client, seconds=15, maximum=8_000_000, delay=.35, full_text_seconds=42):
        self.client = client
        self.seconds = seconds
        self.full_text_seconds = full_text_seconds
        self.maximum = maximum
        self.delay = delay
        self.slots = asyncio.Semaphore(8)
        self.search_cache = OrderedDict()
        self.oai_slot = asyncio.Lock()
        self.oai_next = 0.0

    async def retrieve(self, data, *, cache_scope=None):
        key = (cache_scope, data.query) if cache_scope and data.query and not data.pmcid else None
        entry = self.search_cache.pop(key, None) if key else None
        if entry and entry[0] > time.monotonic():
            self.search_cache[key] = entry
            result = json.loads(entry[1])
            result["retrieval"].update(cache="hit", attempts=[])
            return JSONResponse(result)
        if self.slots.locked():
            return failure(503, "PROVIDER_UNAVAILABLE", "Europe PMC is busy. Please retry shortly.", [], True)
        async with self.slots:
            response = await self.full_text(data) if data.pmcid else await self.attempt(
                data, page_size=12 if key else 40, total=self.seconds)
        if key and response.status_code == 200 and len(response.body) <= 256 * 1024:
            result = json.loads(response.body).get("data")
            items = result.get("resultList") if isinstance(result, dict) else None
            if isinstance(items, dict) and isinstance(items.get("result"), list):
                self.search_cache[key] = (time.monotonic() + 120, response.body)
                if len(self.search_cache) > 16:
                    self.search_cache.popitem(last=False)
        return response

    async def full_text(self, data):
        start = time.monotonic()
        reserve = min(12, self.full_text_seconds / 3)
        primary = await self.attempt(data, page_size=40, total=self.full_text_seconds - reserve)
        if primary.status_code not in {502, 504}:
            return primary
        result = json.loads(primary.body)
        if not result.get("retryable") or result.get("retryAfterMs", 0) > 2200 or self.oai_slot.locked():
            return primary
        remaining = min(reserve, self.full_text_seconds - (time.monotonic() - start))
        if remaining <= 0:
            return primary
        attempts = [{**entry, "source": "Europe PMC"} for entry in result.get("attempts", [])]
        async with self.oai_slot:
            return await self.oai_article(data.pmcid, attempts, remaining)

    async def oai_article(self, pmcid, attempts, budget):
        began = time.monotonic()
        status, hint = None, None
        try:
            async with asyncio.timeout(budget):
                await asyncio.sleep(max(0, self.oai_next - time.monotonic()))
                self.oai_next = time.monotonic() + .4
                async with self.client.stream("GET", PMC_OAI_URL, params={
                    "verb": "GetRecord", "identifier": "oai:pubmedcentral.nih.gov:" + pmcid[3:], "metadataPrefix": "pmc"
                }, headers={"Accept": "application/xml", "Accept-Encoding": "gzip, deflate"}, follow_redirects=False,
                        timeout=httpx.Timeout(budget, connect=min(4, budget))) as response:
                    status = response.status_code
                    hint = retry_after(response.headers.get("retry-after"))
                    if response.is_success:
                        raw = await self.read(response)
                        data = open_article_from_oai(raw, pmcid) if raw is not None else None
                        if raw is None or data is not None and len(data) > self.maximum:
                            code = "SOURCE_TOO_LARGE"
                        else:
                            code = None if data else "FULLTEXT_NOT_AVAILABLE"
                    else:
                        code = {403: "FULLTEXT_NOT_AVAILABLE", 404: "FULLTEXT_NOT_AVAILABLE",
                                429: "PROVIDER_RATE_LIMIT"}.get(status, "PROVIDER_HTTP_ERROR")
        except (TimeoutError, httpx.TimeoutException):
            code = "PROVIDER_TIMEOUT"
        except httpx.RequestError:
            code = "PROVIDER_UNAVAILABLE"
        except (ValueError, XML.ParseError, DefusedXmlException):
            code = "SOURCE_INVALID_RESPONSE"
        attempts.append({"number": len(attempts) + 1, "status": status, "elapsedMs": round((time.monotonic() - began) * 1000),
                         "code": code, "source": OAI_SOURCE})
        if code is None:
            return JSONResponse({"data": base64.b64encode(data).decode(), "retrieval": {
                "source": OAI_SOURCE, "fetchedAt": utc_now(), "attempts": attempts, "cache": "miss",
            }})
        if code == "FULLTEXT_NOT_AVAILABLE":
            return failure(404, code, "PubMed Central did not make reusable full text available for this record.", attempts, source=OAI_SOURCE)
        output_status = {"PROVIDER_RATE_LIMIT": 429, "PROVIDER_TIMEOUT": 504, "SOURCE_TOO_LARGE": 413}.get(code, 502)
        message = {
            "PROVIDER_TIMEOUT": "Europe PMC stalled and PubMed Central also reached its retrieval deadline.",
            "PROVIDER_RATE_LIMIT": "PubMed Central limited the request after Europe PMC could not complete it.",
            "SOURCE_TOO_LARGE": "PubMed Central returned an article larger than the 8 MB source limit.",
            "SOURCE_INVALID_RESPONSE": "PubMed Central did not return readable XML for the requested article.",
        }.get(code, "Europe PMC and the PubMed Central fallback could not complete this request.")
        return failure(output_status, code, message,
                       attempts, code in {"PROVIDER_TIMEOUT", "PROVIDER_UNAVAILABLE", "PROVIDER_HTTP_ERROR", "PROVIDER_RATE_LIMIT"},
                       hint, source=OAI_SOURCE)

    async def attempt(self, data, *, page_size, total):
        is_xml = bool(data.pmcid)
        # Full text can take substantially longer to deliver than a metadata page.
        per_attempt = min(22, total) if is_xml else math.ceil(total * 320) / 1000
        path = "/" + data.pmcid + "/fullTextXML" if is_xml else "/search"
        params = None if is_xml else {"query": data.query, "format": "json", "resultType": "core", "pageSize": page_size}
        headers = {"Accept": "application/xml" if is_xml else "application/json", "User-Agent": "scrapeTx/0.3 (public literature search)"}
        started = time.monotonic()
        attempts = []
        for index in range(3):
            now = time.monotonic()
            remaining = total - (now - started)
            if remaining <= 0:
                break
            status, code, hint, retry = None, None, None, False
            try:
                async with asyncio.timeout(min(remaining, per_attempt)):
                    async with self.client.stream("GET", ROOT + path, params=params, headers=headers, follow_redirects=False,
                                                  timeout=httpx.Timeout(per_attempt, connect=min(4, per_attempt), pool=min(3, per_attempt))) as response:
                        status = response.status_code
                        if response.is_success:
                            body = await self.read(response)
                        else:
                            hint = retry_after(response.headers.get("retry-after"))
                            retry = status in {408, 429} or status >= 500
                            code = "PROVIDER_RATE_LIMIT" if status == 429 else "PROVIDER_HTTP_ERROR"
            except (TimeoutError, httpx.TimeoutException):
                code, retry = "PROVIDER_TIMEOUT", True
            except httpx.RequestError:
                code, retry = "PROVIDER_UNAVAILABLE", True
            observation = {"number": index + 1, "status": status, "elapsedMs": round((time.monotonic() - now) * 1000), "code": code}
            attempts.append(observation)
            if code is None:
                if body is None:
                    return failure(413, "SOURCE_TOO_LARGE", "Europe PMC returned a response larger than the source limit.", attempts)
                try:
                    value = base64.b64encode(body).decode() if is_xml else json.loads(body)
                except (ValueError, RecursionError):
                    return failure(502, "SOURCE_INVALID_RESPONSE", "Europe PMC returned unreadable metadata.", attempts)
                return JSONResponse({"data": value, "retrieval": {
                    "source": "Europe PMC", "fetchedAt": utc_now(), "attempts": attempts, "cache": "miss",
                }})
            if is_xml and status in {403, 404}:
                return failure(404, "FULLTEXT_NOT_AVAILABLE", "Europe PMC has no open-access XML for this record.", attempts)
            backoff = max(self.delay * (2 ** index), (hint or 0) / 1000)
            if retry and index < 2 and backoff <= 2.2 and time.monotonic() - started + backoff < total:
                observation["backoffMs"] = round(backoff * 1000)
                await asyncio.sleep(backoff)
                continue
            reason = "timed out" if code == "PROVIDER_TIMEOUT" else f"returned HTTP {status}" if status else "could not be reached"
            return failure(504 if code == "PROVIDER_TIMEOUT" else 429 if status == 429 else 502, code,
                           f"Europe PMC {reason} after {len(attempts)} " + ("attempt." if len(attempts) == 1 else "attempts."),
                           attempts, retry, hint)
        return failure(504, "PROVIDER_TIMEOUT", "Europe PMC exceeded its request deadline.", attempts, True)

    async def read(self, response):
        declared = response.headers.get("content-length", "")
        if declared.isdecimal() and (len(declared) > 12 or int(declared) > self.maximum):
            return None
        body = bytearray()
        async for chunk in response.aiter_bytes():
            if len(body) + len(chunk) > self.maximum:
                return None
            body.extend(chunk)
        return body


async def europe_api(request, key):
    private_credential(request, key)
    try:
        data = EuropeRequest.model_validate(await request_json(request, 4096))
    except ValidationError as exc:
        raise APIError(400, "Invalid Europe PMC request.") from exc
    if bool(data.query) == bool(data.pmcid) or (data.query and CONTROL.search(data.query)) or (data.pmcid and not PMC_ID.fullmatch(data.pmcid)):
        raise APIError(400, "Invalid Europe PMC request.")
    return await while_connected(request, request.app.state.europe.retrieve(data))
