import asyncio
import base64
import json
import math
import re
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

import httpx
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.responses import JSONResponse

from .ai import private_credential
from .core import APIError, request_json, utc_now, while_connected

ROOT = "https://www.ebi.ac.uk/europepmc/webservices/rest"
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


def failure(status, code, message, attempts, retry=False, hint=None):
    data = {"error": message, "code": code, "source": "Europe PMC", "attempts": attempts, "retryable": retry}
    if hint is not None:
        data["retryAfterMs"] = hint
    return JSONResponse(data, status)


class EuropePMC:
    def __init__(self, client, seconds=15, maximum=8_000_000, delay=.35):
        self.client = client
        self.seconds = seconds
        self.maximum = maximum
        self.delay = delay
        self.slots = asyncio.Semaphore(8)

    async def retrieve(self, data):
        if self.slots.locked():
            return failure(503, "PROVIDER_UNAVAILABLE", "Europe PMC is busy. Please retry shortly.", [], True)
        async with self.slots:
            return await self.attempt(data)

    async def attempt(self, data):
        is_xml = bool(data.pmcid)
        path = "/" + data.pmcid + "/fullTextXML" if is_xml else "/search"
        params = None if is_xml else {"query": data.query, "format": "json", "resultType": "core", "pageSize": 40}
        headers = {"Accept": "application/xml" if is_xml else "application/json", "User-Agent": "scrapeTx/0.3 (public literature search)"}
        started = time.monotonic()
        attempts = []
        for index in range(3):
            now = time.monotonic()
            remaining = self.seconds - (now - started)
            if remaining <= 0:
                break
            status, code, hint, retry = None, None, None, False
            try:
                async with asyncio.timeout(min(remaining, math.ceil(self.seconds * 320) / 1000)):
                    async with self.client.stream("GET", ROOT + path, params=params, headers=headers, follow_redirects=False) as response:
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
            if retry and index < 2 and backoff <= 2.2 and time.monotonic() - started + backoff < self.seconds:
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
